"""Builders and answer-key values shared by Agent 2's tests.

The option sets, reasons and parts below are copied by hand from EXPECTED_QUESTIONS.md, never computed by Agent 2's code.
Agent 1's helpers.py isn't touched, so none of Agent 1's mutation groups has to be re-run for Agent 2's test files.
"""

import copy
from functools import cache
from pathlib import Path

from scanner import agent as scanner_agent
from scanner import interpret, keywords

AGENT_1_KEYS = ["repo", "scan_status", "label_basis", "personal_data_fields", "third_party_sdks",
                "collection_endpoints", "consent_signals", "storage_hints", "unknowns"]
QUESTION_IDS = ["national_id_verification", "consent_mechanism", "endpoint_auth", "vendor_data_location",
                "processing_basics"]


# ---------------------------------------------------------------------------
# Agent 1 states
# ---------------------------------------------------------------------------

@cache
def _scan(path: Path) -> dict:
    return scanner_agent.scan_repo(path)


def scanned(path: Path) -> dict:
    """A fixture's Agent 1 state, scanned once per test process.

    Call it only inside a test: conftest.py removes OPENAI_API_KEY for each test, so a scan made there never reaches
    OpenAI. A scan made at import time or in a module-scoped fixture could.
    """
    return copy.deepcopy(_scan(path))


def agent_1_state(fields=(), endpoints=(), sdks=(), hints=(), evidence=(), tools=None, skipped=(), unknowns=None):
    """A complete Agent 1 state, shaped as scan_repo returns it, holding only the findings passed in.

    Every tool reads ok unless tools says otherwise, and unknowns is Agent 1's own E10 answer unless it's given.
    """
    state = {
        "repo": {"path": "/repo", "commit_sha": None, "languages": ["Python"], "files_scanned": 3},
        "scan_status": {
            "tools": {"collect_files": "ok", "personal_data_fields": "ok", "third_party_sdks": "ok",
                      "collection_endpoints": "ok", "consent_signals": "ok", "storage_hints": "ok", "interpret": "ok",
                      **(tools or {})},
            "skipped": list(skipped),
        },
        "label_basis": {"third_party_sdks.data_leaves_country": "model_judgment"},
        "personal_data_fields": list(fields),
        "third_party_sdks": list(sdks),
        "collection_endpoints": list(endpoints),
        "consent_signals": {"found": bool(evidence), "evidence": list(evidence),
                            "searched_for": list(keywords.CONSENT_TERMS)},
        "storage_hints": list(hints),
        "unknowns": [],
    }
    state["unknowns"] = list(unknowns) if unknowns is not None else interpret.unknowns(state)
    return state


def field(name, source="models/user.py", line=10, category=""):
    return {"field": name, "source": source, "line": line, "snippet": f"{name} = db.Column(db.String(64))",
            "category": category, "confidence": "high"}


def endpoint(route, source="app/routes.py", line=19, fields=(), auth=False):
    return {"route": route, "source": source, "line": line, "fields_accepted": list(fields), "auth_required": auth}


def sdk(package, source="requirements.txt", line=1, purpose="analytics"):
    return {"package": package, "source": source, "line": line, "purpose_guess": purpose, "data_leaves_country": ""}


def hint(signal, source=".env", line=1):
    return {"signal": signal, "source": source, "line": line, "implication": ""}


def evidence(kind, source, line, signal="consent"):
    return {"signal": signal, "source": source, "line": line, "kind": kind}


# ---------------------------------------------------------------------------
# The answer key's values, copied by hand from EXPECTED_QUESTIONS.md
# ---------------------------------------------------------------------------

def pointer(key, index, source, line):
    return {"key": key, "index": index, "source": source, "line": line}


def part(part_id, prompt, options, about=None, kind="choice"):
    return {"id": part_id, "about": about, "prompt": prompt, "type": kind, "options": options}


VERIFICATION = [
    {"value": "nafath", "label": "Nafath", "detail": ""},
    {"value": "yakeen", "label": "Yakeen", "detail": ""},
    {"value": "absher", "label": "Absher", "detail": ""},
    {"value": "kyc_provider", "label": "A KYC provider", "detail": "Which provider?"},
    {"value": "another_way", "label": "Another way", "detail": "How?"},
    {"value": "not_verified", "label": "We don't verify them", "detail": ""},
]
ASKED = [
    {"value": "in_code", "label": "In our app or website", "detail": "Which file?"},
    {"value": "elsewhere", "label": "Somewhere else", "detail": "Where?"},
    {"value": "not_yet", "label": "People aren't asked yet", "detail": ""},
]
CHECKED = [
    {"value": "in_code", "label": "In our server code", "detail": "Which file or function?"},
    {"value": "elsewhere", "label": "Outside this codebase", "detail": "Where, for example a gateway or a consent platform?"},
    {"value": "not_yet", "label": "It isn't checked yet", "detail": ""},
]
STORED = [
    {"value": "in_code", "label": "In our database or storage", "detail": "Which table, file or bucket?"},
    {"value": "elsewhere", "label": "Outside this codebase", "detail": "Where, for example a consent platform?"},
    {"value": "not_yet", "label": "It isn't stored yet", "detail": ""},
]
ROUTE = [
    {"value": "open_by_design", "label": "Open by design", "detail": ""},
    {"value": "checked_elsewhere", "label": "Signed-in users only, checked where the scan couldn't see",
     "detail": "Where, for example a before_request hook, inside the handler, or a gateway?"},
    {"value": "not_checked_yet", "label": "Should be signed-in users only, but it isn't checked yet", "detail": ""},
]
VENDOR = [
    {"value": "in_saudi_arabia", "label": "In Saudi Arabia", "detail": ""},
    {"value": "outside_saudi_arabia", "label": "Outside Saudi Arabia", "detail": "Where, if you know?"},
    {"value": "no_personal_data", "label": "We don't send it personal data", "detail": ""},
    {"value": "not_known", "label": "We don't know", "detail": ""},
]
BASIS = [
    {"value": "consent", "label": "We asked for and got the user's explicit consent", "detail": ""},
    {"value": "contract_or_law",
     "label": "It's necessary to fulfil a contract with the user, or required by another law", "detail": ""},
    {"value": "users_interest",
     "label": "It serves the user's own interest and we couldn't reasonably reach them to ask first",
     "detail": "What evidence do you keep that it served the user's interest and that they couldn't be reached?"},
    {"value": "legitimate_interest", "label": "It's a legitimate business interest of ours", "detail": ""},
    {"value": "public_entity", "label": "We're a public entity acting for security or judicial reasons", "detail": ""},
    {"value": "none_apply", "label": "None of these apply", "detail": ""},
    {"value": "not_sure", "label": "We're not sure", "detail": ""},
]
RETENTION = [
    {"value": "until_account_closed", "label": "Until the person closes their account",
     "detail": "How soon after that is it deleted?"},
    {"value": "fixed_period", "label": "For a fixed period", "detail": "How long, counted from when?"},
    {"value": "another_law", "label": "As long as another law requires", "detail": "Which law?"},
    {"value": "not_set", "label": "No period is set yet", "detail": ""},
]

NATIONAL_ID_REASON = ("The scan can't see identity checks made through Nafath, Yakeen, Absher or a KYC provider: none "
                      "publishes a package or host to look for.")
CONSENT_INCOMPLETE = "The scan couldn't read every file consent code could be in."
CONSENT_NOT_FOUND = "The scan found no consent code in the files it read."
CONSENT_BLIND_SPOT = ("The scan recognises consent checks and records only in some shapes of code, so a line it didn't "
                      "find may be one it couldn't read.")
AUTH_REASON = "The scan recognises a sign-in check only as an auth decorator placed under the route decorator."
VENDOR_REASON = ("Where a service keeps data isn't written in code, and no storage setting in this repo places these "
                 "services' data.")
PROCESSING_REASON = "No code can show these, so the scan always leaves them to you."

ANSWER_PART = part("answer", "", VERIFICATION)
UI_PROMPT_PART = part("ui_prompt", "Where are people asked for consent?", ASKED)
SERVER_CHECK_PART = part("server_check", "Where is that consent checked on the server?", CHECKED)
STORAGE_PART = part("storage", "Where is the record stored?", STORED)
PROCESSING_PARTS = [
    part("purpose_of_processing", "What is it used for? Name each use.", [], kind="text"),
    part("legal_basis", "Which legal basis do you rely on to process it?", BASIS),
    part("retention_period", "How long do you keep it?", RETENTION),
]

AUTH_TEXT_TAIL = (" Routes such as signup and login are often open by design. Should any of them accept only signed-in "
                  "users, and if so, where is that checked, for example in a before_request hook, inside the handler, "
                  "or at a gateway?")
PROCESSING_TEXT_TAIL = " Code can't show what this data is used for, the legal basis for processing it, or how long it's kept."

# broken_shop's founder, answering as EXPECTED_QUESTIONS.md's end-to-end run does: retention is skipped.
FOUNDER = {
    "national_id_verification": {"answer": {"choice": "not_verified"}},
    "consent_mechanism": {"ui_prompt": {"choice": "not_yet"}, "server_check": {"choice": "not_yet"},
                          "storage": {"choice": "not_yet"}},
    "endpoint_auth": {"item_1": {"choice": "open_by_design"}},
    "vendor_data_location": {"item_1": {"choice": "outside_saudi_arabia", "text": "United States, Mixpanel's default"}},
    "processing_basics": {
        "purpose_of_processing": {"text": "Creating customer accounts, checking identity before an order ships, "
                                          "and product analytics."},
        "legal_basis": {"choice": "contract_or_law"},
    },
}
FOUNDER_ANSWERS = [
    {"question_id": "national_id_verification",
     "parts": [{"part_id": "answer", "status": "answered", "choice": "not_verified", "text": ""}]},
    {"question_id": "consent_mechanism",
     "parts": [{"part_id": "ui_prompt", "status": "answered", "choice": "not_yet", "text": ""},
               {"part_id": "server_check", "status": "answered", "choice": "not_yet", "text": ""},
               {"part_id": "storage", "status": "answered", "choice": "not_yet", "text": ""}]},
    {"question_id": "endpoint_auth",
     "parts": [{"part_id": "item_1", "status": "answered", "choice": "open_by_design", "text": ""}]},
    {"question_id": "vendor_data_location",
     "parts": [{"part_id": "item_1", "status": "answered", "choice": "outside_saudi_arabia",
                "text": "United States, Mixpanel's default"}]},
    {"question_id": "processing_basics",
     "parts": [{"part_id": "purpose_of_processing", "status": "answered", "choice": "",
                "text": "Creating customer accounts, checking identity before an order ships, and product analytics."},
               {"part_id": "legal_basis", "status": "answered", "choice": "contract_or_law", "text": ""},
               {"part_id": "retention_period", "status": "unanswered", "choice": "", "text": ""}]},
]

# What broken_shop's founder types, part by part, to give FOUNDER's answers at the terminal: a number picks an option,
# words answer a detail or a text part, and an empty line skips.
FOUNDER_TYPES = [
    "6",  # national ID or Iqama numbers: we don't verify them
    "3", "3", "3",  # consent: people aren't asked, it isn't checked, it isn't stored yet
    "1",  # POST /api/v1/signup: open by design
    "2", "United States, Mixpanel's default",  # mixpanel: outside Saudi Arabia, and where
    "Creating customer accounts, checking identity before an order ships, and product analytics.",  # the purpose
    "2",  # legal basis: a contract with the user, or another law
    "",  # retention period: skipped, so it's recorded as unanswered
]
