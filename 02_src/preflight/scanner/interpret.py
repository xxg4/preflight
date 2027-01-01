"""The one LLM call that finishes Agent 1's output: labels on findings Python already found (C1).

The model sets three labels and nothing else, one per list:

- ``personal_data_fields[].category``, from the field's name and the line that defines it;
- ``storage_hints[].implication``, from the line and the region facts ``storage.region_facts`` resolves in Python;
- ``third_party_sdks[].data_leaves_country``, the model's knowledge of a vendor alone, which ``label_basis`` marks as
  model judgment. Nothing asks the model to connect it to a storage hint.

The request goes once to gpt-5.6-luna on the OpenAI API directly (key OPENAI_API_KEY), with reasoning off and temperature
0, and carries only what those labels need: never a source file, an endpoint or a consent line. A strict JSON schema
makes the API hold the reply to the contract's keys and values, instead of trusting the prompt to name them. The reply is
still checked in code before anything from it is kept. Every finding sent must come back exactly once, with its source
and line unchanged and a label from the contract's values, and after the merge nothing but the three labels may differ.
A reply that fails either check is refused whole. gpt-5.6-luna has no dated snapshot to pin, so the model each reply
reports is logged, and tests/check_live_labels.py checks live labels against the answer key by hand.

Around the request, on every path (made, skipped because there is nothing to label, or failed), Python sets
``unknowns`` by E10, ``label_basis`` to ``LABEL_BASIS``, ``storage_hints[].regions`` from ``storage.region_facts`` (E6),
and ``scan_status.tools.interpret`` to ok or failed. A failure never stops the scan: the state comes back with its
labels still empty, the way a tool failing in agent.py costs its own list and nothing more. Retry lives here and nowhere else, for the failures a second
attempt can get past.
"""

import copy
import json
import logging
import os

import openai
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from scanner import collect, consent, redact, storage

logger = logging.getLogger(__name__)

MODEL = "gpt-5.6-luna"
REQUEST_TIMEOUT_SECONDS = 60.0
MAX_ATTEMPTS = 3
RETRY_WAIT = wait_exponential_jitter(initial=1, max=20)

# Failures a second attempt can get past: a timeout or dropped connection (APITimeoutError is an APIConnectionError),
# a rate limit, a server error, and JSON that didn't parse. A bad key, a bad request, a reply cut off or a reply that
# broke the rules would come back the same at temperature 0, so they are not retried.
TRANSIENT_ERRORS = (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError, json.JSONDecodeError)

OK, FAILED = "ok", "failed"

# The only fields the model sets, one per list. A test pins exactly these three: a fourth must fail it until someone
# decides whether that field labels a finding or is the model's judgment, and so belongs in LABEL_BASIS.
LABELS = {
    "personal_data_fields": "category",
    "third_party_sdks": "data_leaves_country",
    "storage_hints": "implication",
}

# What a label rests on when it isn't a finding. category and implication each label a line at its own source and line;
# data_leaves_country is the model's general knowledge of where a vendor keeps data, with no source and line behind it.
# The same on every run, so Agent 4's code can check it instead of trusting a doc to have been read.
LABEL_BASIS = {"third_party_sdks.data_leaves_country": "model_judgment"}

# The contract's values for the two closed labels; implication is plain text.
ALLOWED = {
    "category": ("identifier", "sensitive_identifier", "financial", "health", "location", "biometric", "other"),
    "data_leaves_country": ("likely", "possible", "unlikely", "unknown"),
}

# E10. No finder can show these three, so no scan outcome changes them.
ALWAYS_UNKNOWN = ("purpose_of_processing", "legal_basis", "retention_period")
# The consent kinds that together show a mechanism: they asked, they enforced it, and they can prove it.
MECHANISM_KINDS = frozenset({"ui_prompt", "server_check", "storage"})

SYSTEM_PROMPT = """\
You label findings from a code scan for a review under Saudi Arabia's Personal Data Protection Law (PDPL).

The user message is a JSON object with three lists: personal_data_fields, third_party_sdks and storage_hints. You may \
not add, remove, or modify any finding. Only set the one label named below for each item.

Reply with one JSON object with the same three keys. Each list holds exactly one entry per item sent: the item's id, \
source and line, copied unchanged, and the one label named below for that list. Use only the values listed for a label.

personal_data_fields: set "category" from the field's name and the line that defines it, to one of:
- sensitive_identifier: a government or official identity number, such as a national ID, iqama, passport or licence number
- financial: bank, card, payment or income data
- health: medical, health or disability data
- location: an address, coordinates or other data about where a person is
- biometric: fingerprints, face, voice or other body data used to identify a person
- identifier: other data that identifies or contacts a person, such as a name, email, phone number, username or date of birth
- other: personal data that fits none of these

third_party_sdks: set "data_leaves_country" from what you know about the vendor behind the package: whether data sent \
through it is processed outside Saudi Arabia, to one of:
- likely: the vendor processes it outside Saudi Arabia
- unlikely: the vendor processes data only inside Saudi Arabia
- possible: the vendor can keep data inside or outside Saudi Arabia, depending on how it is set up
- unknown: you don't know where the vendor processes data
purpose_guess is context only.

storage_hints: set "implication" to one plain sentence on where this line says data is kept, based only on the line \
and its regions:
- a region with status in_kingdom: the data stays in Saudi Arabia; name the provider, region and city
- a region with status not_in_kingdom: the data is held outside Saudi Arabia; name the provider and region
- a region with status announced_not_live: the region is announced but not live, so it keeps no data in Saudi Arabia yet
- status unknown, or no regions: the line names where data is stored, but not whether that is inside Saudi Arabia
Never say data stays in Saudi Arabia unless a region's status is in_kingdom.
"""


class NoApiKey(RuntimeError):
    """OPENAI_API_KEY isn't set, so no request can be made."""


class SecretInPayload(RuntimeError):
    """Something redact() would mask is still in the payload, so nothing was sent (C3, E8)."""


class ReplyRefused(RuntimeError):
    """The model's reply broke C1, or didn't finish, so none of it was kept."""


class FindingsChanged(RuntimeError):
    """The merge changed something besides the three labels (C1), so none of it was kept."""


# When the OpenAI account can't pay for a request, OpenAI answers 429, as for a rate limit: the code insufficient_quota
# when the account has no credit left, and project_spend_limit_exceeded when the project has reached the spending limit
# set for it. Either is retried like any rate limit, which cannot help but costs only seconds. Once the retries run out, each is said as
# what it is, in the log, the terminal and on the page, rather than as a rate limit. The spend limit is checked first,
# since OpenAI may type it insufficient_quota as well. The Judge's call and its re-search say it in the same words,
# through retried() below.
NO_CREDIT = "the OpenAI account has no credit left: add credit to it, then run this again"
SPEND_LIMIT = "the OpenAI project has reached its spending limit: raise the limit, then run this again"
SPENT_QUOTA, SPEND_LIMIT_REACHED = "insufficient_quota", "project_spend_limit_exceeded"


class CannotSpend(RuntimeError):
    """OpenAI refused the request because the account can't pay for it, and retrying could not change that."""


class NoCredit(CannotSpend):
    """The OpenAI account has no credit left."""


class SpendLimitReached(CannotSpend):
    """The OpenAI project has reached the spending limit set for it."""


def cannot_spend(error: BaseException) -> CannotSpend | None:
    """The plain form of a rate limit that is really the account unable to pay, or None for any other failure."""
    if not isinstance(error, openai.RateLimitError):
        return None
    named = {getattr(error, "code", None), getattr(error, "type", None)}
    if SPEND_LIMIT_REACHED in named:
        return SpendLimitReached(SPEND_LIMIT)
    if SPENT_QUOTA in named:
        return NoCredit(NO_CREDIT)
    return None


def retried(retrying: Retrying, request, *args):
    """``retrying(request, *args)``, with a spent quota or a spend limit raised in plain words once the retries have
    run out."""
    try:
        return retrying(request, *args)
    except openai.RateLimitError as error:
        plainly = cannot_spend(error)
        if plainly is not None:
            raise plainly from error
        raise


def said(error: BaseException) -> str:
    """A failure as the log names it: an account that can't pay in plain words, anything else by type and message."""
    return str(error) if isinstance(error, CannotSpend) else f"{type(error).__name__}: {error}"


def label(state: dict, files: dict[str, str]) -> dict:
    """Return the scan with its labels, unknowns, label_basis, regions and interpret status set. Never raises.

    ``files`` is the collector's ``{path: text}``, which ``storage.region_facts`` reads. If labelling fails, the state
    comes back with every label still empty and ``scan_status.tools.interpret`` failed. ``regions`` is set before the
    request and never by the model, so a failed or refused reply costs the labels and never the in-Kingdom facts.
    """
    labelled = copy.deepcopy(state)
    labelled["label_basis"] = dict(LABEL_BASIS)
    labelled["unknowns"] = unknowns(labelled)
    _set_regions(labelled, files)
    tools = labelled["scan_status"]["tools"]
    tools["interpret"] = OK
    try:
        items = _items(labelled)
        if not any(items.values()):
            logger.info("nothing to label: no personal data fields, SDKs or storage hints, so OpenAI wasn't called")
            return labelled
        _refuse_secrets(items)
        reply = _ask(make_client(), items)
        _check_reply(reply, items)
        merged = _merged(labelled, reply)
        _check_unchanged(labelled, merged)
    except Exception as error:  # noqa: BLE001 - a failure costs the labels, never the scan
        tools["interpret"] = FAILED
        logger.error("labelling failed (%s), so category, data_leaves_country and implication stay empty",
                     said(error))
        return labelled
    logger.debug("labelled %s", ", ".join(f"{len(items[key])} {key}" for key in LABELS))
    return merged


def unknowns(state: dict) -> list[str]:
    """E10: what the code couldn't show, in the contract's order, for Agent 2 to ask the founder.

    ``purpose_of_processing``, ``legal_basis`` and ``retention_period`` always, because no finder can show them.
    ``consent_mechanism`` when no consent evidence was found, or when the consent read was incomplete and the evidence
    lacks a ``ui_prompt``, a ``server_check`` or a ``storage`` line. The read was incomplete when consent_signals isn't
    ok, or when the collector couldn't fully read a file consent.py reads. Only a skipped entry's tool and source count,
    never its reason -- with one exception, the collector's own mark for a bundled copy of a published library
    (collect.bundled_library), which is not where the founder's consent code could be. And a kind found in
    the evidence can't be taken back by a file that wasn't read.
    """
    signals, status = state["consent_signals"], state["scan_status"]
    incomplete = status["tools"]["consent_signals"] != OK or any(
        entry["tool"] == "collect_files" and entry["source"] is not None and consent.reads(entry["source"])
        and not collect.bundled_library(entry["reason"])
        for entry in status["skipped"]
    )
    kinds = {item.get("kind") for item in signals["evidence"]}
    if not signals["found"] or (incomplete and not MECHANISM_KINDS <= kinds):
        return [*ALWAYS_UNKNOWN, "consent_mechanism"]
    return list(ALWAYS_UNKNOWN)


def _set_regions(state: dict, files: dict[str, str]) -> None:
    """E6: resolve each storage hint's region codes in Python and carry the answer in the state.

    Whether a region is in the Kingdom is decided here, from the tables in ``keywords.py``, and never by the model.
    Carrying the answer is what lets the agents downstream read the decision instead of the sentence the model wrote
    about it (``implication``), which is prose and cannot be matched on. An empty list is itself a fact: the line names
    no region, as ``S3_BUCKET=broken-shop-signups`` does. It is set before the request, so no reply can affect it.

    A line that cannot be resolved at all is a bug in this scanner, not an answer about the line, so it is never left
    to read as one: the hint's facts are empty and ``scan_status.skipped`` names the file, the way an unread file is
    recorded everywhere else. This function never raises, so ``label`` keeps its promise not to.
    """
    for hint in state["storage_hints"]:
        try:
            hint["regions"] = storage.region_facts(files, hint["source"], hint["line"])
        except Exception as error:  # noqa: BLE001 - one unresolvable line costs its own facts, not the scan
            hint["regions"] = []
            state["scan_status"]["skipped"].append({
                "tool": "storage_hints", "source": hint["source"],
                "reason": f"error: {type(error).__name__}: {error}"})
            logger.error("could not resolve the regions on %s:%s (%s: %s), so its regions are empty and the scan "
                         "says so in scan_status.skipped", hint["source"], hint["line"], type(error).__name__, error)


def make_client() -> openai.OpenAI:
    """The OpenAI client. Its key comes from OPENAI_API_KEY only (C4), and its own retries are off, because tenacity's
    are the ones that apply."""
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise NoApiKey("OPENAI_API_KEY is not set, so no request was made")
    return openai.OpenAI(api_key=key, max_retries=0, timeout=REQUEST_TIMEOUT_SECONDS)


def _items(state: dict) -> dict[str, list[dict]]:
    """What the model is sent: the findings of each labelled list, numbered, with only what their label needs.

    The region facts come from the state, where ``_set_regions`` already put them, so the model is shown exactly what
    the output carries and the line is never resolved twice.
    """
    return {
        "personal_data_fields": [
            {"id": index, "source": field["source"], "line": field["line"], "field": field["field"],
             "snippet": field["snippet"]}
            for index, field in enumerate(state["personal_data_fields"])
        ],
        "third_party_sdks": [
            {"id": index, "source": sdk["source"], "line": sdk["line"], "package": sdk["package"],
             "purpose_guess": sdk["purpose_guess"]}
            for index, sdk in enumerate(state["third_party_sdks"])
        ],
        "storage_hints": [
            {"id": index, "source": hint["source"], "line": hint["line"], "signal": hint["signal"],
             "regions": hint["regions"]}
            for index, hint in enumerate(state["storage_hints"])
        ],
    }


def _refuse_secrets(items: dict) -> None:
    """The second check (C3, E8): send nothing while a string bound for OpenAI holds something redact() would mask."""
    places = redact.unredacted({"system": SYSTEM_PROMPT, "user": items})
    if places:
        logger.error("nothing was sent to OpenAI: secret-shaped text is still in %s. A finder skipped redact() at "
                     "capture, so the fix belongs in that finder, not here", ", ".join(places))
        raise SecretInPayload(f"secret-shaped text in {', '.join(places)}")


def _ask(client: openai.OpenAI, items: dict) -> object:
    """Make the request, retrying only the failures a second attempt can get past, and return the reply's JSON value."""
    retrying = Retrying(stop=stop_after_attempt(MAX_ATTEMPTS), wait=RETRY_WAIT, reraise=True,
                        retry=retry_if_exception_type(TRANSIENT_ERRORS), before_sleep=_log_retry)
    return retried(retrying, _request, client, items)


def _request(client: openai.OpenAI, items: dict) -> object:
    completion = client.chat.completions.create(
        model=MODEL, temperature=0, reasoning_effort="none", response_format=_reply_format(),
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": json.dumps(items, ensure_ascii=False)}],
    )
    # gpt-5.6-luna can't be pinned to a dated snapshot, so a change behind the name shows up here.
    logger.info("reply from %s", completion.model)
    choice = completion.choices[0]
    if choice.finish_reason != "stop":
        raise ReplyRefused(f"the reply stopped before it finished (finish_reason {choice.finish_reason!r})")
    if choice.message.refusal:
        raise ReplyRefused(f"the model refused to label the findings: {choice.message.refusal}")
    return json.loads(choice.message.content)


def _reply_format() -> dict:
    """The strict JSON schema the API holds the reply to (C1), built from LABELS and ALLOWED so it can't drift from them.

    Each labelled list is required, and each entry has exactly id, source, line and that list's label, limited to the
    contract's values where the contract has them. _check_reply still checks everything a schema can't: that the ids,
    sources and lines are the ones sent, each once.
    """
    return {"type": "json_schema", "json_schema": {"name": "labels", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": list(LABELS),
        "properties": {key: {"type": "array", "items": _entry_schema(name)} for key, name in LABELS.items()},
    }}}


def _entry_schema(name: str) -> dict:
    value = {"type": "string", "enum": list(ALLOWED[name])} if name in ALLOWED else {"type": "string"}
    return {"type": "object", "additionalProperties": False, "required": ["id", "source", "line", name],
            "properties": {"id": {"type": "integer"}, "source": {"type": "string"}, "line": {"type": "integer"},
                           name: value}}


def _log_retry(retry_state) -> None:
    error = retry_state.outcome.exception()
    logger.warning("the OpenAI request failed (%s: %s), retrying: attempt %d of %d", type(error).__name__, error,
                   retry_state.attempt_number + 1, MAX_ATTEMPTS)


def _check_reply(reply: object, items: dict) -> None:
    """C1 on the reply: each finding sent comes back exactly once, source and line unchanged, with an allowed label."""
    if not isinstance(reply, dict):
        raise ReplyRefused(f"the reply is a JSON {type(reply).__name__}, not an object")
    if unexpected := sorted(set(reply) - set(LABELS)):
        raise ReplyRefused(f"the reply sets what the model may not: {', '.join(unexpected)}")
    for key, name in LABELS.items():
        sent, returned = items[key], reply.get(key, [])  # a list sent empty may be left out
        # The id check below would also catch a wrong count. The count stays because it's the check C1 names and it
        # gives the clearer message, so mutate.py has no mutant for it: removing it changes a message, not a result.
        if len(returned) != len(sent):
            raise ReplyRefused(f"{key}: {len(sent)} findings were sent and {len(returned)} came back")
        for entry in returned:
            if not isinstance(entry, dict) or set(entry) != {"id", "source", "line", name}:
                raise ReplyRefused(f"{key}: an entry doesn't have exactly id, source, line and {name}")
        ids = [entry["id"] for entry in returned]
        if any(type(index) is not int for index in ids) or sorted(ids) != list(range(len(sent))):
            raise ReplyRefused(f"{key}: the ids that came back aren't the ids sent, each once")
        for entry in returned:
            original = sent[entry["id"]]
            if type(entry["line"]) is not int or (entry["source"], entry["line"]) != (original["source"], original["line"]):
                raise ReplyRefused(f"{key}[{entry['id']}]: its source or line changed")
            value = entry[name]
            allowed = value in ALLOWED[name] if name in ALLOWED else isinstance(value, str) and bool(value.strip())
            if not allowed:
                raise ReplyRefused(f"{key}[{entry['id']}]: {name} {value!r} isn't an allowed value")


def _merged(state: dict, reply: dict) -> dict:
    """A copy of the state with each label from the reply on the finding its id names."""
    merged = copy.deepcopy(state)
    for key, name in LABELS.items():
        for entry in reply.get(key, []):
            merged[key][entry["id"]][name] = entry[name].strip()
    return merged


def _check_unchanged(before: dict, after: dict) -> None:
    """C1 after the merge: the same count of findings, at the same sources and lines, and only the labels different.

    ``_check_reply`` guards against the model; this guards against the merge, so a changed finding never leaves Agent 1.
    The count and the source/line pairs are the checks C1 names, and the last comparison covers them too: they stay for
    their clearer messages, which is why mutate.py has a mutant only for the last one.
    """
    for key in ("personal_data_fields", "third_party_sdks", "collection_endpoints", "storage_hints",
                "consent_signals.evidence"):
        was, now = _findings(before, key), _findings(after, key)
        if len(was) != len(now):
            raise FindingsChanged(f"{key}: {len(was)} findings went in and {len(now)} came out")
        if [(item["source"], item["line"]) for item in was] != [(item["source"], item["line"]) for item in now]:
            raise FindingsChanged(f"{key}: a source or line changed")
    if _without_labels(before) != _without_labels(after):
        raise FindingsChanged("something besides category, data_leaves_country and implication changed")


def _findings(state: dict, key: str) -> list[dict]:
    return state["consent_signals"]["evidence"] if key == "consent_signals.evidence" else state[key]


def _without_labels(state: dict) -> dict:
    blank = copy.deepcopy(state)
    for key, name in LABELS.items():
        for finding in blank[key]:
            finding[name] = ""
    return blank
