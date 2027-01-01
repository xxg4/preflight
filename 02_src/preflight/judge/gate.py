"""The relevance gate: one model call per legal point, judging only the articles Python already delivered (C8).

Roughly half of what Agent 3 sends for a point does not belong to it -- measured at 27 right, 30 defensible and 46
wrong across the two test repos -- because it retrieves without a reranker and is deliberately liberal: a missing
article cannot be recovered downstream and a wrong one can be dropped. Dropping them is this module's whole job, and
Agent 3's own note says so: "Judging relevance is yours."

    judge(point, matches, state, client) -> {"verdict", "summary", "unclear_because", "kept", "dropped"}

The model is asked two things about one point: which of the articles sent actually apply to it, one sentence each, and
what the verdict is. It is given the point, the evidence resolved through rag.pointers, and every paragraph Agent 3
returned for that point with its lead-in and its cross-referenced partners.

It is not given relevance_score or rank. Without a reranker that score is the rank-fusion score, which measures how
far two rankings agreed rather than whether an article applies: every point's top three fall between 0.029 and 0.045
whether right or wrong (EXPECTED.md), so showing it could only mislead. A partner is shown as context and may not be
cited: it came from the hand-approved map rather than from the search, and it is context for the paragraph it sits
under, not an answer to the point.

**A reply that invents an article is unrepresentable, not merely refused.** The schema's article id is an enum of
exactly the ids sent for this point, built per call, so the API itself holds the reply to them. Python checks again
anyway, the way interpret.py does: a schema cannot check that every id sent came back, exactly once.

Every article gets a ``why``, kept or dropped. A drop reason is not bookkeeping: it is what the re-search loop writes
its next query from.
"""

import json
import logging

import openai
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from judge import wording as w
from judge.rules import answered, evidence_items, in_kingdom_city
from scanner import collect, redact, storage
from scanner.interpret import (MAX_ATTEMPTS, MODEL, RETRY_WAIT, TRANSIENT_ERRORS, NoApiKey,  # noqa: F401
                               ReplyRefused, SecretInPayload, make_client, retried)

logger = logging.getLogger(__name__)

# Each request is given 60 seconds: the Judge's calls use the labelling client, interpret.make_client, and its
# timeout, which every evaluated run had.

SYSTEM_PROMPT = """\
You judge one finding from a code scan against Saudi Arabia's Personal Data Protection Law (PDPL), for a founder \
about to launch.

You are given one point, the evidence behind it, and the articles a search returned for it. Roughly half of those \
articles do not belong to this point: the search is deliberately liberal and has no reranker. Your first job is to \
say which ones genuinely apply.

For every article sent, set "applies" and give one sentence of "why".
- applies true: read against this point's own evidence, this article states a duty that binds this controller for \
this finding. Say in one sentence what the duty is and why it binds here.
- applies false: it does not. Say in one sentence what is wrong with it for this point -- the wrong subject, the \
wrong kind of processing, a duty that falls on someone else, or an article about something this point is not.
Two articles are known to match plain identifier fields wrongly: Law Article 27 and Implementing Regulation Article \
30, both about scientific, research and statistical processing. Neither applies to an online shop.
An article shown as a cross-reference is context for the article above it. Do not judge it and do not cite it.

Then set "verdict" for the point as a whole:
- "violated": the code or the founder's own answer establishes that a duty is not met. Absence of evidence is never \
this.
- "satisfied": there is evidence in the code or the answers that the duty is met. This never means the founder is \
compliant, only that this point's duty is shown to be met.
- "unclear": anything else. Use it whenever the evidence is incomplete: a scan tool that did not read everything, a \
missing consent record that may be a shape the scanner cannot read, a question the founder was never asked, a route \
with no sign-in check the scanner recognised. Never guess to avoid it. It is the most useful answer you can give, \
because the founder can act on it.

"summary" is one or two plain sentences for the founder: what the evidence shows and what it means. Address them as \
"you" and "your code". Name the file and line where there is one. Do not cite article numbers; the articles are \
listed beside it. Do not recommend a fix.

"unclear_because" is a list of plain reasons, one per cause, and is empty unless the verdict is "unclear". Say what \
specifically is not known and why, naming the scan status, the unread file or the unasked question where that is the \
cause.

Two things the scan cannot tell you, which you must not read as facts:
- auth_required false means no auth decorator sat under the route decorator. It does not mean the route is open: a \
check in a before_request hook, inside the handler, under a custom decorator, or at a gateway all read as false.
- An empty list of third-party packages, or of request fields, means the scanner found none in the shapes it reads, \
not that there are none.

A national ID or Iqama number is a high-risk identifier, but it is not Sensitive Data: the Law's list of Sensitive \
Data in Article 1 has never contained identifiers, before or after Royal Decree M/148, so never call one \
Sensitive Data.
"""


def judge(point: dict, matches: list[dict], state: dict, client: openai.OpenAI) -> dict:
    """Judge one point against its own articles. Raises for a reply that breaks the contract; the caller records it.

    Every article comes back with a reason, kept or dropped, and the caller keeps both: the kept ones support the
    verdict, and the dropped ones are what the re-search loop writes its next query from.
    """
    payload = _payload(point, matches, state)
    _refuse_secrets(payload)
    reply, model = _ask(client, payload)
    _check_reply(reply, matches)

    verdicts = {article["id"]: article for article in reply["articles"]}
    kept, dropped = [], []
    for rank, match in enumerate(matches, start=1):
        said = verdicts[match["id"]]
        why = redact.redact(said["why"].strip())
        if said["applies"]:
            kept.append({"match_id": match["id"], "citation": match["citation"], "display": match["display"],
                         "why": why, "text": match.get("text", "")})
        else:
            dropped.append({"match_id": match["id"], "display": match["display"], "why": why})
    return {"verdict": reply["verdict"],
            "summary": _in_kingdom_first(redact.redact(reply["summary"].strip()), point, state),
            "unclear_because": [redact.redact(line.strip()) for line in reply["unclear_because"] if line.strip()],
            "kept": kept, "dropped": dropped, "model": model}


# ---------------------------------------------------------------------------
# What the model is sent
# ---------------------------------------------------------------------------

def _payload(point: dict, matches: list[dict], state: dict) -> dict:
    payload = {
        "point": {"finding_ref": point["finding_ref"], "kind": point.get("kind", ""),
                  "topic": point.get("topic", "")},
        "evidence": evidence_lines(point, state),
        "scan_coverage": _coverage(state, point),
        "articles": [_article(match) for match in matches],
    }
    city = in_kingdom_city(point, state)
    if city:
        payload["instruction"] = w.IN_KINGDOM_OPENING.format(city=city)
    return payload


def evidence_lines(point: dict, state: dict) -> list[str]:
    """Each piece of evidence as one plain line, resolved through rag.pointers rather than read a second way."""
    lines = []
    for pointer, item in evidence_items(point, state):
        line = _line(pointer, item)
        if line:
            lines.append(line)
    return lines


def _line(pointer: dict, item: object) -> str:
    key = pointer.get("key", "")
    if not isinstance(item, dict):
        return f"{key}: {item}" if item else ""
    where = f" ({item['source']}:{item['line']})" if item.get("source") and item.get("line") else ""
    if key == "personal_data_fields":
        return (f"stores the field {item['field']}{where}, categorised {item.get('category') or 'unlabelled'}, "
                f"name confidence {item.get('confidence', '')}: {item.get('snippet', '')}")
    if key == "third_party_sdks":
        return (f"depends on the package {item['package']}{where}, which the package dictionary calls "
                f"{item.get('purpose_guess', 'unknown')}")
    if key == "collection_endpoints":
        fields = ", ".join(item.get("fields_accepted") or []) or "none the scanner could read"
        return (f"serves the route {item['route']}{where}; request keys read in the handler: {fields}; "
                f"auth decorator recognised under the route decorator: {item.get('auth_required')}")
    if key.startswith("consent_signals"):
        if "index" not in pointer:
            found = item.get("found")
            return (f"consent signals: found={found}, {len(item.get('evidence', []))} lines of evidence, "
                    f"{len(item.get('searched_for', []))} terms searched for")
        return f"consent evidence of kind {item.get('kind')}{where}: {item.get('signal', '')}"
    if key == "storage_hints":
        regions = "; ".join(f"{fact.get('region')} ({fact.get('provider') or 'provider not named'}, "
                            f"{fact.get('status')}{', ' + fact['detail'] if fact.get('detail') else ''})"
                            for fact in item.get("regions") or []) or "the line names no region"
        if storage.is_api_region_header(str(item.get("signal", ""))):
            # Data is sent to this region to be processed, and nothing is kept there by this line.
            return (f"API region setting{where}: {item.get('signal', '')} -- the region an API request is processed "
                    f"in, not where data is stored; regions resolved in Python: {regions}")
        return f"storage configuration{where}: {item.get('signal', '')} -- regions resolved in Python: {regions}"
    if key == "answers":
        said = item.get("text") or ""
        return (f"the founder answered {pointer.get('part_id')}: {item.get('choice') or '(free text)'}"
                f"{' -- ' + said if said else ''}")
    return f"{key}: {json.dumps(item, ensure_ascii=False)}"


def _coverage(state: dict, point: dict) -> dict:
    """How much of the repo was read, so "unclear" can name an unread file rather than guess past it.

    ``unknowns`` is not a list of what is unknown. E10 fills it with purpose_of_processing, legal_basis and
    retention_period on every repo and every path, because no *finder* can show them -- which is exactly why Agent 2
    asks the founder. Sent as "what no code can show", the model read it as "unknown" on every point that turns on
    an answer, in all five evaluation runs, while the next line of the payload carried the founder's answer. So it is
    sent as what it is: topics code cannot show, split into the ones the
    founder answered, which their word settles, and the ones still open.

    And never "in the evidence above" when it is not: a topic is listed as in the evidence only when one of its answers is among this point's own pointers; one the founder answered
    elsewhere is listed as such, and the model is told not to assume what it says.
    """
    status = state.get("scan_status") or {}
    topics = list(state.get("unknowns", []))
    answered = [topic for topic in topics if founder_answered(state, topic)]
    here = _answered_parts_in(point, state)
    shown = [topic for topic in answered if any(part in here for part in ANSWERS_FOR_TOPIC.get(topic, ()))]
    skipped = status.get("skipped", [])
    libraries: dict[str, int] = {}
    for entry in skipped:
        library = collect.bundled_library(entry.get("reason", ""))
        if library:
            libraries[library] = libraries.get(library, 0) + 1
    coverage = {"tools": status.get("tools", {}),
                "files_the_scan_could_not_fully_read": [f"{entry.get('source')}: {entry.get('reason')}"
                                                        for entry in skipped
                                                        if not collect.bundled_library(entry.get("reason", ""))]}
    if libraries:
        # Named apart from unread code, so a finding never cites a published library as a gap in the scan.
        coverage["bundled_libraries_not_read"] = {
            "note": "Copies of published libraries, known by their licence banners and names. They are not the "
                    "founder's code, and not reading them is not a gap in the scan.",
            "files_per_library": libraries}
    return {**coverage,
            "topics_code_cannot_show": {
                "note": "No code can show these, so the founder was asked. A topic under "
                        "answered_in_the_evidence_above is settled by the founder's answer, which is in the evidence "
                        "above, and is not unknown. A topic under answered_but_not_shown_for_this_point was answered, "
                        "but that answer is not part of this point's evidence: do not assume what it says. A topic "
                        "under still_unanswered was not answered.",
                "answered_in_the_evidence_above": shown,
                "answered_but_not_shown_for_this_point": [topic for topic in answered if topic not in shown],
                "still_unanswered": [topic for topic in topics if topic not in answered]}}


def _answered_parts_in(point: dict, state: dict) -> set[tuple[str, str]]:
    """(question_id, part_id) for each answered part this point's own evidence points at."""
    answers = state.get("answers") or []
    found = set()
    for pointer in point.get("evidence") or []:
        index = pointer.get("index")
        if pointer.get("key") == "answers" and isinstance(index, int) and 0 <= index < len(answers):
            found.add((answers[index].get("question_id"), pointer.get("part_id")))
    return found


# Which of Agent 2's answered parts settles each topic unknowns can name. The three processing topics are parts of
# processing_basics under their own names; consent_mechanism is settled once the founder said, for any of its three
# kinds, where consent is asked for, checked or stored -- or that it is not.
ANSWERS_FOR_TOPIC = {
    "purpose_of_processing": (("processing_basics", "purpose_of_processing"),),
    "legal_basis": (("processing_basics", "legal_basis"),),
    "retention_period": (("processing_basics", "retention_period"),),
    "consent_mechanism": (("consent_mechanism", "ui_prompt"), ("consent_mechanism", "server_check"),
                          ("consent_mechanism", "storage")),
}


def founder_answered(state: dict, topic: str) -> bool:
    """Whether the founder answered the part of Agent 2's questions that settles this topic."""
    return any(answered(state, question, part) is not None for question, part in ANSWERS_FOR_TOPIC.get(topic, ()))


def _article(match: dict) -> dict:
    """One paragraph as the model sees it: no relevance_score and no rank, which measure agreement, not relevance."""
    shown = {"id": match["id"], "citation": match["display"], "title": match.get("title", ""),
             "text": match.get("text", "")}
    if match.get("lead_in"):
        shown["sentence_above_it"] = match["lead_in"]
    related = [{"citation": partner.get("display", ""),
                "paragraphs": [paragraph.get("text", "") for paragraph in partner.get("paragraphs", [])]}
               for partner in match.get("related") or []]
    if related:
        shown["cross_references_for_context_only"] = related
    return shown


def _in_kingdom_first(summary: str, point: dict, state: dict) -> str:
    """Make sure an in-Kingdom point says so, and names its city, before it says anything is unclear.

    The location is the one thing settled here: Agent 1 resolved it in Python from the line itself. The prompt asks
    for it, and this guarantees it, so a founder can never read "unclear" on such a point as doubt about where their
    data is. The fact is Python's, like the region facts it rests on, and never the model's to get wrong.
    """
    city = in_kingdom_city(point, state)
    if not city or (city.lower() in summary.lower() and w.IN_KINGDOM_PHRASE.lower() in summary.lower()):
        return summary
    return f"Your data is held in {city}, inside Saudi Arabia. {summary}"


def _refuse_secrets(payload: dict) -> None:
    """The second check (C3): send nothing while a string bound for OpenAI holds something redact() would mask."""
    places = redact.unredacted({"system": SYSTEM_PROMPT, "user": payload})
    if places:
        logger.error("nothing was sent to OpenAI: secret-shaped text is still in %s. A finder skipped redact() at "
                     "capture, so the fix belongs in that finder, not here", ", ".join(places))
        raise SecretInPayload(f"secret-shaped text in {', '.join(places)}")


# ---------------------------------------------------------------------------
# The request
# ---------------------------------------------------------------------------

def _ask(client: openai.OpenAI, payload: dict) -> tuple[dict, str]:
    retrying = Retrying(stop=stop_after_attempt(MAX_ATTEMPTS), wait=RETRY_WAIT, reraise=True,
                        retry=retry_if_exception_type(TRANSIENT_ERRORS), before_sleep=_log_retry)
    return retried(retrying, _request, client, payload)


def _request(client: openai.OpenAI, payload: dict) -> tuple[dict, str]:
    ids = [article["id"] for article in payload["articles"]]
    completion = client.chat.completions.create(
        model=MODEL, temperature=0, reasoning_effort="none", response_format=reply_format(ids),
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
    )
    logger.info("reply from %s for %s", completion.model, payload["point"]["finding_ref"])
    choice = completion.choices[0]
    if choice.finish_reason != "stop":
        raise ReplyRefused(f"the reply stopped before it finished (finish_reason {choice.finish_reason!r})")
    if choice.message.refusal:
        raise ReplyRefused(f"the model refused to judge the point: {choice.message.refusal}")
    # gpt-5.6-luna can't be pinned to a dated snapshot, so the model each reply reports is carried into judge_status.
    return json.loads(choice.message.content), completion.model or ""


def reply_format(ids: list[str]) -> dict:
    """The strict schema, built per call so the article id can only be one of the ids sent for this point."""
    return {"type": "json_schema", "json_schema": {"name": "judgment", "strict": True, "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["articles", "verdict", "summary", "unclear_because"],
        "properties": {
            "articles": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["id", "applies", "why"],
                "properties": {"id": {"type": "string", "enum": ids},
                               "applies": {"type": "boolean"},
                               "why": {"type": "string"}}}},
            "verdict": {"type": "string", "enum": list(w.VERDICTS)},
            "summary": {"type": "string"},
            "unclear_because": {"type": "array", "items": {"type": "string"}},
        }}}}


def _log_retry(retry_state) -> None:
    error = retry_state.outcome.exception()
    logger.warning("the OpenAI request failed (%s: %s), retrying: attempt %d of %d", type(error).__name__, error,
                   retry_state.attempt_number + 1, MAX_ATTEMPTS)


def _check_reply(reply: object, matches: list[dict]) -> None:
    """C8 on the reply: every article sent comes back exactly once, judged, with a reason, and a verdict that fits.

    The schema already limits the ids to the ones sent and the verdict to the three values. What a schema cannot
    check is that each id came back once and that none was left out, which is the difference between a judgment of
    this point's articles and a judgment of some of them.
    """
    if not isinstance(reply, dict):
        raise ReplyRefused(f"the reply is a JSON {type(reply).__name__}, not an object")
    sent = [match["id"] for match in matches]
    returned = reply.get("articles")
    if not isinstance(returned, list):
        raise ReplyRefused("the reply has no list of articles")
    if len(returned) != len(sent):
        raise ReplyRefused(f"{len(sent)} articles were sent and {len(returned)} came back")
    for article in returned:
        if not isinstance(article, dict) or set(article) != {"id", "applies", "why"}:
            raise ReplyRefused("an article doesn't have exactly id, applies and why")
    if sorted(article["id"] for article in returned) != sorted(sent):
        raise ReplyRefused("the article ids that came back aren't the ids sent, each once")
    for article in returned:
        if not isinstance(article["applies"], bool):
            raise ReplyRefused(f"{article['id']}: applies isn't true or false")
        if not str(article["why"]).strip():
            raise ReplyRefused(f"{article['id']}: no reason was given, and a drop reason is what a re-search needs")
    if reply.get("verdict") not in w.VERDICTS:
        raise ReplyRefused(f"verdict {reply.get('verdict')!r} isn't one of the three")
    if not str(reply.get("summary", "")).strip():
        raise ReplyRefused("the summary is empty")
    because = reply.get("unclear_because")
    if not isinstance(because, list) or any(not isinstance(line, str) for line in because):
        raise ReplyRefused("unclear_because isn't a list of strings")
    said = [line for line in because if line.strip()]
    if bool(said) != (reply["verdict"] == w.UNCLEAR):
        raise ReplyRefused(f"verdict {reply['verdict']!r} with {len(said)} reasons: unclear_because is filled for "
                           "unclear and empty for anything else")
