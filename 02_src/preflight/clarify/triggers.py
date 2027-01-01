"""Decide which questions Agent 2 asks, and build each one, from Agent 1's state alone.

Each function reads only the parts of the state its tool is given, and returns {"status", "question"}: "triggered"
with the question, or "not_triggered" or "no_evidence" with None. Everything here is decided in Python, the same way
on every run, and never by a model: Agent 2 makes no model call.

Every value from the scan that goes into a question's words passes through redact() as it's placed, the way Agent 1's
finders redact at capture (C3). Pointers copy Agent 1's source and line exactly, so a citation never breaks, and each
part's pointer is its own copy, so the check in agent.py reads every pointer on its own.
"""

from dataclasses import dataclass

from scanner import collect, consent, keywords, storage
# fields.py's reading of a name, so a national ID is recognised in the same spellings on both sides of the pipeline.
from scanner.fields import _words as name_words
from scanner.redact import redact

from clarify import wording

TRIGGERED, NOT_TRIGGERED, NO_EVIDENCE = "triggered", "not_triggered", "no_evidence"

_ID_NAMES = frozenset(name_words(term) for term in wording.NATIONAL_ID_TERMS + wording.IQAMA_TERMS)


# ---------------------------------------------------------------------------
# The five questions
# ---------------------------------------------------------------------------

def national_id_question(personal_data_fields: list[dict], collection_endpoints: list[dict]) -> dict:
    """Asked when a stored column or a request key names a national ID or an Iqama number, citing each place."""
    evidence = [_pointer("personal_data_fields", index, item) for index, item in enumerate(personal_data_fields)
                if _is_id_name(item["field"])]
    evidence += [_pointer("collection_endpoints", index, item) for index, item in enumerate(collection_endpoints)
                 if any(_is_id_name(key) for key in item["fields_accepted"])]
    if not evidence:
        return _not_asked(NOT_TRIGGERED)
    places = list(dict.fromkeys(_place(item) for item in evidence))  # two findings on one line are cited once
    text = wording.NATIONAL_ID_TEXT.format(places=_listed(places))
    return _asked("national_id_verification", text, wording.NATIONAL_ID_REASON, evidence,
                  [_part("answer", "", "verification")])


def consent_question(consent_signals: dict, unknowns: list[str], scan_status: dict,
                     personal_data_fields: list[dict], collection_endpoints: list[dict]) -> dict:
    """Asked about each of ui_prompt, server_check and storage the evidence lacks, naming the kinds it does show.

    unknowns carries consent_mechanism exactly when found is false or a kind is missing from an incomplete read (E10),
    so asking whenever a kind is missing covers both of STATUS.md's cases, and they are never asked twice.
    """
    evidence = consent_signals["evidence"]
    first = {}
    for index, item in enumerate(evidence):
        first.setdefault(item["kind"], index)
    shown = [kind for kind in wording.CONSENT_KINDS if kind in first]
    missing = [kind for kind in wording.CONSENT_KINDS if kind not in first]
    if not missing:
        return _not_asked(NOT_TRIGGERED)
    if shown:
        clauses = [(wording.CONSENT_FIRST_CLAUSES if position == 0 else wording.CONSENT_LATER_CLAUSES)[kind].format(
            place=_place(evidence[first[kind]])) for position, kind in enumerate(shown)]
        opening = wording.CONSENT_FOUND.format(clauses=_joined(clauses))
        cited = [_pointer("consent_signals.evidence", first[kind], evidence[first[kind]]) for kind in shown]
    elif evidence:
        opening = wording.CONSENT_MENTIONED.format(place=_place(evidence[0]))
        cited = [_pointer("consent_signals.evidence", 0, evidence[0])]
    else:
        anchor = _data_anchor(personal_data_fields, collection_endpoints, [])
        if anchor is None:
            return _not_asked(NO_EVIDENCE)
        opening = wording.CONSENT_NONE_FOUND.format(data=anchor.data)
        cited = anchor.evidence
    if _consent_read_incomplete(scan_status):
        reason = wording.CONSENT_INCOMPLETE
    elif not evidence:
        reason = wording.CONSENT_NOT_FOUND
    else:
        reason = wording.CONSENT_BLIND_SPOT
    parts = [_part(kind, wording.CONSENT_PROMPTS[kind], wording.CONSENT_OPTIONS[kind]) for kind in missing]
    return _asked("consent_mechanism", f"{opening} {_asks(missing)}", reason, cited, parts)


def auth_question(collection_endpoints: list[dict]) -> dict:
    """Asked when a route that takes data has no recognised sign-in check, with an answer slot per route."""
    routes = [(index, item) for index, item in enumerate(collection_endpoints) if not item["auth_required"]]
    if not routes:
        return _not_asked(NOT_TRIGGERED)
    evidence = [_pointer("collection_endpoints", index, item) for index, item in routes]
    named = [f"{redact(item['route'])} ({_place(item)})" for _, item in routes]
    text = wording.AUTH_TEXT.format(routes=_listed(named))
    return _asked("endpoint_auth", text, wording.AUTH_REASON, evidence, _item_parts(named, evidence, "route"))


def vendor_question(third_party_sdks: list[dict], storage_hints: list[dict]) -> dict:
    """Asked about each SDK whose provider no storage hint places, with an answer slot per SDK.

    A hint places a provider when Agent 1's own region_facts, reading the hint's signal alone, resolves a region to that
    provider with a known status. Agent 2 has only the state, not the repo's files, so a provider named elsewhere in the
    file, such as a Terraform provider block, places nothing: that costs an extra question, never a missed one.
    """
    placed = _placed_providers(storage_hints)
    vendors = [(index, item) for index, item in enumerate(third_party_sdks)
               if wording.PACKAGE_PROVIDERS.get(item["package"]) not in placed]
    if not vendors:
        return _not_asked(NOT_TRIGGERED)
    evidence = [_pointer("third_party_sdks", index, item) for index, item in vendors]
    named = [f"{redact(item['package'])} ({_place(item)})" for _, item in vendors]
    text = wording.VENDOR_TEXT.format(services=_listed(named))
    return _asked("vendor_data_location", text, wording.VENDOR_REASON, evidence, _item_parts(named, evidence, "vendor"))


def processing_question(unknowns: list[str], personal_data_fields: list[dict], collection_endpoints: list[dict],
                        consent_signals: dict) -> dict:
    """Asked about the purpose, legal basis and retention period unknowns holds, one part each, citing the data."""
    topics = [topic for topic in wording.PROCESSING_TOPICS if topic in unknowns]
    if not topics:
        return _not_asked(NOT_TRIGGERED)
    anchor = _data_anchor(personal_data_fields, collection_endpoints, consent_signals["evidence"])
    if anchor is None:
        return _not_asked(NO_EVIDENCE)
    noun = wording.DATA_NOUNS[anchor.kind]
    things = [wording.PROCESSING_CANT_SHOW[topic].format(noun=noun) for topic in topics]
    text = wording.PROCESSING_TEXT.format(opening=anchor.opening, things=_either(things))
    parts = [_part(topic, wording.PROCESSING_PROMPTS[topic], wording.PROCESSING_OPTIONS[topic]) for topic in topics]
    return _asked("processing_basics", text, wording.PROCESSING_REASON, anchor.evidence, parts)


# ---------------------------------------------------------------------------
# What the questions cite
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Anchor:
    kind: str  # "fields", "routes" or "form": which of the three the scan could cite
    opening: str  # the sentence that opens processing_basics
    data: str  # the same, as the end of the consent question's "..., and your app {data}."
    evidence: list
    listing: str = ""  # the fields or routes as data lists them, which display.py points back to; "" for a form
    count: int = 0  # how many fields or routes the listing names, those counted as "and N more" included


def _data_anchor(personal_data_fields: list[dict], collection_endpoints: list[dict], consent_evidence: list[dict]):
    """The data a question can cite: the stored columns, else the routes that take data, else a consent prompt."""
    if personal_data_fields:
        first = {}
        for index, item in enumerate(personal_data_fields):
            first.setdefault(item["field"], index)
        named = [f"{redact(name)} ({_place(personal_data_fields[index])})" for name, index in first.items()]
        cited = list(first.values())[:wording.LIST_LIMIT]
        order = cited + [index for index in range(len(personal_data_fields)) if index not in cited]
        listing = _listed(named)
        data = wording.STORES.format(fields=listing)
        return _Anchor("fields", wording.APP_OPENING.format(data=data), data,
                       [_pointer("personal_data_fields", index, personal_data_fields[index]) for index in order],
                       listing, len(named))
    routes = [(index, item) for index, item in enumerate(collection_endpoints) if item["fields_accepted"]]
    if routes:
        listing = _listed([f"{redact(item['route'])} ({_place(item)})" for _, item in routes])
        data = wording.TAKES.format(routes=listing)
        return _Anchor("routes", wording.APP_OPENING.format(data=data), data,
                       [_pointer("collection_endpoints", index, item) for index, item in routes], listing, len(routes))
    prompts = [(index, item) for index, item in enumerate(consent_evidence) if item["kind"] == "ui_prompt"]
    if prompts:
        index, item = prompts[0]
        return _Anchor("form", wording.FORM_OPENING.format(place=_place(item)), "",
                       [_pointer("consent_signals.evidence", index, item)])
    return None


def _placed_providers(storage_hints: list[dict]) -> set[str]:
    placed = set()
    for hint in storage_hints:
        for fact in storage.region_facts({hint["source"]: hint["signal"]}, hint["source"], 1):
            if fact["status"] != "unknown":  # an unknown provider always resolves to unknown
                placed.add(fact["provider"])
    return placed


def _consent_read_incomplete(scan_status: dict) -> bool:
    """E10's test for an incomplete consent read, as interpret.unknowns applies it: only a skipped entry's tool and
    source count, only a file consent.py would read, and never a bundled copy of a published library."""
    return scan_status["tools"]["consent_signals"] != "ok" or any(
        entry["tool"] == "collect_files" and entry["source"] is not None and consent.reads(entry["source"])
        and not collect.bundled_library(entry["reason"])
        for entry in scan_status["skipped"])


def _is_id_name(name: str) -> bool:
    """True when a name is a national ID or Iqama name, read the way fields.py reads one (E9)."""
    words = name_words(name)
    if not name.isascii():  # Arabic puts the owner after the thing owned, so a term anywhere in the name counts
        return any(words[start:start + len(term)] == term for term in _ID_NAMES for start in range(len(words)))
    if not words or words[0] in keywords.FLAG_WORDS:
        return False
    end = len(words)
    while True:  # an English name ends with the term, and transform words may follow it: national_id_hash
        if any(words[start:end] in _ID_NAMES for start in range(end)):
            return True
        if end == 0 or words[end - 1] not in keywords.TRANSFORM_WORDS:
            return False
        end -= 1


# ---------------------------------------------------------------------------
# Building a question
# ---------------------------------------------------------------------------

def _asked(question_id: str, text: str, reason: str, evidence: list[dict], parts: list[dict]) -> dict:
    return {"status": TRIGGERED, "question": {"id": question_id, "text": text,
                                             "why_asked": {"reason": reason, "evidence": evidence}, "parts": parts}}


def _not_asked(status: str) -> dict:
    return {"status": status, "question": None}


def _part(part_id: str, prompt: str, options: str | None, about: dict | None = None) -> dict:
    return {"id": part_id, "about": about, "prompt": prompt, "type": "text" if options is None else "choice",
            "options": [] if options is None else
            [{"value": value, "label": label, "detail": detail} for value, label, detail in wording.OPTIONS[options]]}


def _item_parts(named: list[str], evidence: list[dict], options: str) -> list[dict]:
    """One answer slot per listed item, up to the limit, each with its own copy of the item's pointer."""
    return [_part(f"item_{number}", name, options, about=dict(pointer))
            for number, (name, pointer) in enumerate(zip(named[:wording.LIST_LIMIT], evidence), start=1)]


def _pointer(key: str, index: int, item: dict) -> dict:
    return {"key": key, "index": index, "source": item["source"], "line": item["line"]}


def _place(item: dict) -> str:
    return f"{redact(item['source'])}:{item['line']}"


def _listed(items: list[str]) -> str:
    """Up to five items, joined, with any beyond the fifth counted rather than listed."""
    if len(items) > wording.LIST_LIMIT:
        return wording.MORE.format(listed=", ".join(items[:wording.LIST_LIMIT]), count=len(items) - wording.LIST_LIMIT)
    return _joined(items)


def _joined(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _either(items: list[str]) -> str:
    """'A', 'A or B', or 'A, B, or C'."""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} or {items[1]}"
    return ", ".join(items[:-1]) + ", or " + items[-1]


def _asks(kinds: list[str]) -> str:
    """One question naming each missing kind, as STATUS.md's example joins two: 'A, and B?'."""
    asks = [wording.CONSENT_ASKS[kind] for kind in kinds]
    asks[0] = asks[0][0].upper() + asks[0][1:]
    return (asks[0] if len(asks) == 1 else ", ".join(asks[:-1]) + ", and " + asks[-1]) + "?"
