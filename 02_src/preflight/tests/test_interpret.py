"""interpret.py: the one LLM call (C1), and what Python sets around it on every path.

Python sets unknowns (E10), label_basis and scan_status.tools.interpret whether the call is made, skipped or fails.
Nothing here reaches OpenAI: conftest.py removes OPENAI_API_KEY for every test, and a test that needs a reply gives the
real openai client an httpx MockTransport, so the SDK builds the request and parses the reply exactly as it would
online. Expected values are copied from EXPECTED.md and the fixture files, never computed by the scanner.
"""

import copy
import json
import logging
import shutil

import httpx
import openai
import pytest
from tenacity import wait_none

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS, write_bytes
from scanner import agent, consent, interpret, storage

ALL_FOUR = ["purpose_of_processing", "legal_basis", "retention_period", "consent_mechanism"]
THREE = ["purpose_of_processing", "legal_basis", "retention_period"]
LABEL_BASIS = {"third_party_sdks.data_leaves_country": "model_judgment"}
FINDER_TOOLS = ["collect_files", "personal_data_fields", "third_party_sdks", "collection_endpoints", "consent_signals",
                "storage_hints"]

AWS_IRELAND = {"region": "eu-west-1", "provider": "aws", "status": "not_in_kingdom", "detail": None}

# What broken_shop's labelling sends, from EXPECTED.md's broken_shop tables: ids per list, the labelled lists only.
BROKEN_SHOP_PAYLOAD = {
    "personal_data_fields": [
        {"id": 0, "source": "models/user.py", "line": 10, "field": "email",
         "snippet": "email = db.Column(db.String(255), unique=True, nullable=False)"},
        {"id": 1, "source": "models/user.py", "line": 11, "field": "phone",
         "snippet": "phone = db.Column(db.String(20), nullable=False)"},
        {"id": 2, "source": "models/user.py", "line": 12, "field": "national_id",
         "snippet": "national_id = db.Column(db.String(10), unique=True, nullable=False)"},
        {"id": 3, "source": "models/user.py", "line": 13, "field": "date_of_birth",
         "snippet": "date_of_birth = db.Column(db.Date, nullable=False)"},
    ],
    "third_party_sdks": [
        {"id": 0, "source": "requirements.txt", "line": 4, "package": "mixpanel", "purpose_guess": "analytics"},
        {"id": 1, "source": "requirements.txt", "line": 5, "package": "boto3", "purpose_guess": "cloud_storage"},
    ],
    "storage_hints": [
        {"id": 0, "source": ".env.example", "line": 4,
         "signal": "DATABASE_URL=postgresql://[REDACTED]@broken-shop-db.cx7kq2m9p4ab.eu-west-1.rds.amazonaws.com:5432/shop",
         "regions": [AWS_IRELAND]},
        {"id": 1, "source": ".env.example", "line": 5, "signal": "AWS_REGION=eu-west-1", "regions": [AWS_IRELAND]},
        {"id": 2, "source": ".env.example", "line": 6, "signal": "S3_BUCKET=broken-shop-signups", "regions": []},
        {"id": 3, "source": "app/routes.py", "line": 15,
         "signal": 's3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"), '
                   'aws_access_key_id="[REDACTED]", aws_secret_access_key="[REDACTED]")',
         "regions": [AWS_IRELAND]},
    ],
}

IMPLICATIONS = [
    "Postgres on AWS RDS in eu-west-1 (Ireland), so the data is held outside Saudi Arabia.",
    "The AWS region is eu-west-1 (Ireland), outside Saudi Arabia.",
    "Names an S3 bucket; this line doesn't say which region holds it.",
    "The S3 client falls back to eu-west-1 (Ireland), outside Saudi Arabia.",
]

# A reply the model could give to BROKEN_SHOP_PAYLOAD, with EXPECTED.md's labels.
BROKEN_SHOP_REPLY = {
    "personal_data_fields": [
        {"id": 0, "source": "models/user.py", "line": 10, "category": "identifier"},
        {"id": 1, "source": "models/user.py", "line": 11, "category": "identifier"},
        {"id": 2, "source": "models/user.py", "line": 12, "category": "sensitive_identifier"},
        {"id": 3, "source": "models/user.py", "line": 13, "category": "identifier"},
    ],
    "third_party_sdks": [
        {"id": 0, "source": "requirements.txt", "line": 4, "data_leaves_country": "likely"},
        {"id": 1, "source": "requirements.txt", "line": 5, "data_leaves_country": "possible"},
    ],
    "storage_hints": [
        {"id": index, "source": source, "line": line, "implication": implication}
        for index, ((source, line), implication) in enumerate(zip(
            [(".env.example", 4), (".env.example", 5), (".env.example", 6), ("app/routes.py", 15)], IMPLICATIONS))
    ],
}


# ---------------------------------------------------------------------------
# An OpenAI that never leaves the machine
# ---------------------------------------------------------------------------

SERVED_MODEL = "gpt-5.6-luna-served-offline"  # what the offline API says served the reply, distinct from the request


def completion(content: str | None, finish_reason: str = "stop", refusal: str | None = None) -> dict:
    """The body of a chat completion response, with every field the API returns."""
    return {
        "id": "chatcmpl-offline", "object": "chat.completion", "created": 1758000000, "model": SERVED_MODEL,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content, "refusal": refusal},
                     "logprobs": None, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


class CutOff:
    """A reply the model stopped writing before it finished, with its finish_reason."""

    def __init__(self, content: str, finish_reason: str = "length"):
        self.content, self.finish_reason = content, finish_reason


class Refusal:
    """A strict-schema refusal: no content, and the model's reason in the refusal field."""

    def __init__(self, reason: str):
        self.reason = reason


class OfflineOpenAI:
    """The real openai client over an httpx MockTransport, answering each request from a script.

    A scripted reply is the JSON value the model returns, a string of raw content, a CutOff, a (status, error body)
    pair, or an httpx exception class to raise. The last one repeats when the script runs out.
    """

    def __init__(self, *replies):
        self.replies = replies
        self.requests: list[dict] = []

    def client(self) -> openai.OpenAI:
        return openai.OpenAI(api_key="sk-test-not-a-key", base_url="https://openai.invalid/v1", max_retries=0,
                             http_client=httpx.Client(transport=httpx.MockTransport(self.answer)))

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        if isinstance(reply, type) and issubclass(reply, httpx.TransportError):
            raise reply("offline test failure", request=request)
        if isinstance(reply, tuple):
            status, body = reply
            return httpx.Response(status, json=body)
        if isinstance(reply, CutOff):
            return httpx.Response(200, json=completion(reply.content, reply.finish_reason))
        if isinstance(reply, Refusal):
            return httpx.Response(200, json=completion(None, refusal=reply.reason))
        return httpx.Response(200, json=completion(reply if isinstance(reply, str) else json.dumps(reply)))


@pytest.fixture
def offline(monkeypatch):
    """offline(*replies) gives interpret.py an OfflineOpenAI answering from that script, and returns it."""
    monkeypatch.setattr(interpret, "RETRY_WAIT", wait_none())

    def install(*replies) -> OfflineOpenAI:
        fake = OfflineOpenAI(*replies)
        monkeypatch.setattr(interpret, "make_client", fake.client)
        return fake

    return install


def labels(state: dict) -> dict[str, list[str]]:
    return {
        "category": [finding["category"] for finding in state["personal_data_fields"]],
        "data_leaves_country": [sdk["data_leaves_country"] for sdk in state["third_party_sdks"]],
        "implication": [hint["implication"] for hint in state["storage_hints"]],
    }


UNLABELLED = {"category": ["", "", "", ""], "data_leaves_country": ["", ""], "implication": ["", "", "", ""]}


def without_labels(state: dict) -> dict:
    """The state with the three labels blanked and the interpret status left out: everything the call must not change."""
    state = copy.deepcopy(state)
    for key, label in (("personal_data_fields", "category"), ("third_party_sdks", "data_leaves_country"),
                       ("storage_hints", "implication")):
        for finding in state[key]:
            finding[label] = ""
    del state["scan_status"]["tools"]["interpret"]
    return state


def copy_of(fixture, tmp_path):
    root = tmp_path / fixture.name
    shutil.copytree(fixture, root)
    return root


# ---------------------------------------------------------------------------
# The call: once, with C1's settings, carrying only what the three labels need
# ---------------------------------------------------------------------------

def entry_schema(label: str, value: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": ["id", "source", "line", label],
            "properties": {"id": {"type": "integer"}, "source": {"type": "string"}, "line": {"type": "integer"},
                           label: value}}


# The strict JSON schema C1 requires on every request, written out by hand from the contract's values.
REPLY_FORMAT = {"type": "json_schema", "json_schema": {"name": "labels", "strict": True, "schema": {
    "type": "object", "additionalProperties": False,
    "required": ["personal_data_fields", "third_party_sdks", "storage_hints"],
    "properties": {
        "personal_data_fields": {"type": "array", "items": entry_schema("category", {"type": "string", "enum": [
            "identifier", "sensitive_identifier", "financial", "health", "location", "biometric", "other"]})},
        "third_party_sdks": {"type": "array", "items": entry_schema("data_leaves_country", {"type": "string", "enum": [
            "likely", "possible", "unlikely", "unknown"]})},
        "storage_hints": {"type": "array", "items": entry_schema("implication", {"type": "string"})},
    },
}}}


def test_one_request_with_c1_settings_and_only_the_three_labelled_lists(offline):
    """C1's settings: gpt-5.6-luna with reasoning off, temperature 0, and the strict schema, so the API itself holds the
    reply to the contract's keys and values. The payload carries what the labels need and no more: not
    collection_endpoints, not consent_signals, not a file's text."""
    fake = offline(BROKEN_SHOP_REPLY)

    agent.scan_repo(BROKEN_SHOP)

    request, = fake.requests
    assert (request["model"], request["temperature"], request["reasoning_effort"]) == ("gpt-5.6-luna", 0, "none")
    assert request["response_format"] == REPLY_FORMAT
    system, user = request["messages"]
    assert (system["role"], user["role"]) == ("system", "user")
    assert json.loads(user["content"]) == BROKEN_SHOP_PAYLOAD


def test_the_model_that_served_each_reply_is_logged(offline, caplog):
    """gpt-5.6-luna has no dated snapshot to pin, so the model name the API reports goes into the log on every reply."""
    offline(BROKEN_SHOP_REPLY)

    with caplog.at_level(logging.INFO, logger="scanner.interpret"):
        agent.scan_repo(BROKEN_SHOP)

    assert any(SERVED_MODEL in record.getMessage() for record in caplog.records if record.levelno == logging.INFO)


def test_the_system_prompt_says_plainly_that_no_finding_may_change(offline):
    fake = offline(BROKEN_SHOP_REPLY)

    agent.scan_repo(BROKEN_SHOP)

    assert "may not add, remove, or modify any finding" in fake.requests[0]["messages"][0]["content"]


def test_each_label_lands_on_its_own_finding_and_nothing_else_changes(offline):
    unlabelled = agent.scan_repo(BROKEN_SHOP)  # no key under test, so this is the scan before labelling
    offline({key: list(reversed(items)) for key, items in BROKEN_SHOP_REPLY.items()})  # matched by id, not position

    state = agent.scan_repo(BROKEN_SHOP)

    assert labels(state) == {
        "category": ["identifier", "identifier", "sensitive_identifier", "identifier"],
        "data_leaves_country": ["likely", "possible"],
        "implication": IMPLICATIONS,
    }
    assert state["scan_status"]["tools"]["interpret"] == "ok"
    assert without_labels(state) == without_labels(unlabelled)


def test_a_repo_with_nothing_to_label_makes_no_request(offline):
    """clean_shop_js has no personal data fields, SDKs or storage hints: no cost, and nothing for the model to invent."""
    fake = offline(BROKEN_SHOP_REPLY)

    state = agent.scan_repo(CLEAN_SHOP_JS)

    assert fake.requests == []
    assert state["scan_status"]["tools"]["interpret"] == "ok"
    assert state["unknowns"] == THREE


def test_one_labelled_list_is_enough_to_make_the_request(tmp_path, offline):
    """A reply may leave out a list that was sent empty."""
    write_bytes(tmp_path, "requirements.txt", b"mixpanel\n")
    fake = offline({"third_party_sdks": [
        {"id": 0, "source": "requirements.txt", "line": 1, "data_leaves_country": "likely"}]})

    state = agent.scan_repo(tmp_path)

    assert len(fake.requests) == 1
    assert state["third_party_sdks"][0]["data_leaves_country"] == "likely"
    assert state["scan_status"]["tools"]["interpret"] == "ok"


def test_the_client_takes_its_key_from_the_environment_and_leaves_retrying_to_tenacity(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-key")

    client = interpret.make_client()

    assert client.api_key == "sk-test-not-a-key"
    assert client.max_retries == 0  # the SDK's own retries would multiply tenacity's
    assert 0 < client.timeout <= 120  # the SDK's default is ten minutes


# ---------------------------------------------------------------------------
# C1, checked in code: a reply that adds, drops or changes a finding is refused whole
# ---------------------------------------------------------------------------

# --------------------------------------------------------------------------
# regions: the in-Kingdom facts Python resolved, carried on every path (E6)
# --------------------------------------------------------------------------

BROKEN_SHOP_REGIONS = [[AWS_IRELAND], [AWS_IRELAND], [], [AWS_IRELAND]]
DAMMAM = {"region": "me-central2", "provider": "gcp", "status": "in_kingdom", "detail": "Dammam"}


def regions(state: dict) -> list[list[dict]]:
    return [hint["regions"] for hint in state["storage_hints"]]


def test_every_storage_hint_carries_the_regions_python_resolved(offline):
    offline(BROKEN_SHOP_REPLY)

    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["interpret"] == "ok"
    assert regions(state) == BROKEN_SHOP_REGIONS


def test_a_line_that_names_no_region_carries_an_empty_regions_list(offline):
    """[] is the fact that the line names no region, not a gap where nothing was computed."""
    offline(BROKEN_SHOP_REPLY)

    hint = agent.scan_repo(BROKEN_SHOP)["storage_hints"][2]

    assert hint["signal"] == "S3_BUCKET=broken-shop-signups" and hint["regions"] == []


def test_a_failed_labelling_call_still_leaves_every_regions_list_set(offline):
    """regions is Python's answer, not the model's, so losing the labels must never lose it (C1)."""
    offline(["personal_data_fields", "third_party_sdks"])            # not a JSON object: refused

    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert labels(state) == UNLABELLED
    assert regions(state) == BROKEN_SHOP_REGIONS


def test_a_refused_reply_still_leaves_every_regions_list_set(offline):
    offline(reply_where(lambda r: r["third_party_sdks"].pop()))      # a finding dropped: refused

    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert regions(state) == BROKEN_SHOP_REGIONS


def test_regions_are_set_when_no_call_could_be_made_at_all():
    """No OPENAI_API_KEY, so make_client raises before any request: the labels are lost, the regions are not."""
    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert regions(state) == BROKEN_SHOP_REGIONS


def test_an_in_kingdom_region_is_carried_with_the_city_that_makes_it_one():
    state = agent.scan_repo(CLEAN_SHOP)

    assert DAMMAM in [fact for hint in state["storage_hints"] for fact in hint["regions"]]


def test_a_region_that_cannot_be_resolved_leaves_no_region_of_its_own_and_says_so(offline, monkeypatch):
    """Resolution failing is a bug here, not an answer about the line, so [] is never left to read as one."""
    offline(BROKEN_SHOP_REPLY)
    monkeypatch.setattr(storage, "region_facts", lambda files, source, line: 1 / 0)

    state = agent.scan_repo(BROKEN_SHOP)

    assert regions(state) == [[], [], [], []]
    named = [entry for entry in state["scan_status"]["skipped"] if entry["tool"] == "storage_hints"]
    assert [entry["source"] for entry in named] == [".env.example", ".env.example", ".env.example", "app/routes.py"]
    assert all(entry["reason"].startswith("error: ZeroDivisionError") for entry in named)
    assert state["scan_status"]["tools"]["interpret"] == "ok"      # the labels themselves were unaffected


def test_the_regions_sent_to_the_model_are_the_ones_the_state_carries(offline):
    """One computation, not two: the payload reads the field rather than resolving the line again."""
    fake = offline(BROKEN_SHOP_REPLY)

    state = agent.scan_repo(BROKEN_SHOP)

    sent = json.loads(fake.requests[0]["messages"][1]["content"])["storage_hints"]
    assert [hint["regions"] for hint in sent] == regions(state)


def reply_where(change):
    reply = copy.deepcopy(BROKEN_SHOP_REPLY)
    change(reply)
    return reply


REFUSED = [
    pytest.param(lambda r: r["third_party_sdks"].append(
        {"id": 2, "source": "requirements.txt", "line": 6, "data_leaves_country": "likely"}), id="a-finding-added"),
    pytest.param(lambda r: r["third_party_sdks"].pop(), id="a-finding-dropped"),
    pytest.param(lambda r: r.pop("personal_data_fields"), id="a-list-sent-with-findings-left-out"),
    pytest.param(lambda r: r["third_party_sdks"][0].update(line=3), id="a-line-changed"),
    pytest.param(lambda r: r["personal_data_fields"][0].update(source="models/account.py"), id="a-source-changed"),
    pytest.param(lambda r: r["third_party_sdks"][0].update(line="4"), id="a-line-turned-into-a-string"),
    pytest.param(lambda r: r["third_party_sdks"][0].update(line=4.0), id="a-line-turned-into-a-float"),
    pytest.param(lambda r: r["third_party_sdks"].__setitem__(1, dict(r["third_party_sdks"][0])),
                 id="one-finding-labelled-twice-and-another-not-at-all"),
    pytest.param(lambda r: r["third_party_sdks"][1].update(id=7), id="an-id-never-sent"),
    pytest.param(lambda r: r["personal_data_fields"][2].update(category="government_id"), id="a-category-outside-the-contract"),
    pytest.param(lambda r: r["third_party_sdks"][0].update(data_leaves_country="probably"),
                 id="data-leaves-country-outside-the-contract"),
    pytest.param(lambda r: r["storage_hints"][0].update(implication="  "), id="an-empty-implication"),
    pytest.param(lambda r: r["storage_hints"][0].update(implication=None), id="an-implication-that-isnt-text"),
    pytest.param(lambda r: r["third_party_sdks"][0].update(purpose_guess="payments"), id="purpose-guess-upgraded"),
    pytest.param(lambda r: r["personal_data_fields"][0].update(confidence="low"), id="confidence-changed"),
    pytest.param(lambda r: r["storage_hints"][1].pop("implication"), id="a-label-missing"),
    pytest.param(lambda r: r.update(collection_endpoints=[]), id="a-list-the-model-may-not-touch"),
    pytest.param(lambda r: r.update(unknowns=["legal_basis"]), id="unknowns-in-the-reply"),
    pytest.param(lambda r: r.update(storage_hints={}), id="a-list-that-isnt-a-list"),
]


@pytest.mark.parametrize("change", REFUSED)
def test_a_reply_that_changes_the_findings_is_refused_and_none_of_its_labels_kept(offline, change):
    unlabelled = agent.scan_repo(BROKEN_SHOP)
    fake = offline(reply_where(change))

    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert labels(state) == UNLABELLED
    assert without_labels(state) == without_labels(unlabelled)
    assert len(fake.requests) == 1  # the model broke the rules, which a retry at temperature 0 would repeat


def test_a_reply_that_isnt_a_json_object_is_refused(offline):
    offline(["personal_data_fields", "third_party_sdks"])

    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert labels(state) == UNLABELLED


TAMPERED = [
    pytest.param(lambda s: s["third_party_sdks"][0].update(line=99), id="a-line-moved"),
    pytest.param(lambda s: s["personal_data_fields"].pop(), id="a-finding-dropped"),
    pytest.param(lambda s: s["collection_endpoints"][0].update(auth_required=True), id="an-endpoint-changed"),
    pytest.param(lambda s: s["consent_signals"]["evidence"].append(
        {"signal": "consent", "source": "app/routes.py", "line": 18, "kind": "other"}), id="consent-evidence-added"),
    pytest.param(lambda s: s["storage_hints"][2].update(signal="S3_BUCKET=elsewhere"), id="a-signal-rewritten"),
]


@pytest.mark.parametrize("tamper", TAMPERED)
def test_a_merge_that_changes_a_finding_is_caught_even_after_the_reply_passed(offline, monkeypatch, tamper):
    """The reply check guards against the model; this one guards against interpret.py's own merge (C1)."""
    unlabelled = agent.scan_repo(BROKEN_SHOP)
    offline(BROKEN_SHOP_REPLY)
    merge = interpret._merged

    def tampering(state, reply):
        merged = merge(state, reply)
        tamper(merged)
        return merged

    monkeypatch.setattr(interpret, "_merged", tampering)
    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert without_labels(state) == without_labels(unlabelled)
    assert labels(state) == UNLABELLED


# ---------------------------------------------------------------------------
# Failures: the scan still comes back, labels empty, the failure recorded
# ---------------------------------------------------------------------------

def test_without_an_api_key_nothing_is_sent_and_the_labels_stay_empty(caplog):
    with caplog.at_level(logging.ERROR, logger="scanner.interpret"):
        state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert labels(state) == UNLABELLED
    assert state["unknowns"] == ALL_FOUR
    assert any("OPENAI_API_KEY" in record.getMessage() for record in caplog.records)


RATE_LIMITED = {"error": {"message": "Rate limit reached", "type": "requests", "code": "rate_limit_exceeded"}}
SERVER_ERROR = {"error": {"message": "The server had an error", "type": "server_error", "code": None}}
TRANSIENT = [
    pytest.param((429, RATE_LIMITED), id="rate-limited"),
    pytest.param((500, SERVER_ERROR), id="server-error"),
    pytest.param(httpx.ReadTimeout, id="timeout"),
    pytest.param(httpx.ConnectError, id="connection-refused"),
    pytest.param('{"personal_data_fields": [', id="malformed-json"),
]


@pytest.mark.parametrize("failure", TRANSIENT)
def test_a_transient_failure_is_retried_and_a_later_success_kept(offline, failure):
    fake = offline(failure, BROKEN_SHOP_REPLY)

    state = agent.scan_repo(BROKEN_SHOP)

    assert len(fake.requests) == 2
    assert state["scan_status"]["tools"]["interpret"] == "ok"
    assert labels(state)["category"] == ["identifier", "identifier", "sensitive_identifier", "identifier"]


@pytest.mark.parametrize("failure", TRANSIENT)
def test_a_transient_failure_that_persists_stops_at_the_third_attempt(offline, failure, caplog):
    fake = offline(failure)

    with caplog.at_level(logging.WARNING, logger="scanner.interpret"):
        state = agent.scan_repo(BROKEN_SHOP)

    assert len(fake.requests) == 3
    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert labels(state) == UNLABELLED
    assert sum("retrying" in record.getMessage() for record in caplog.records) == 2


def test_a_strict_schema_refusal_is_reported_as_a_refusal_and_not_retried(offline, caplog):
    """Under a strict schema the model can decline, leaving content empty and saying why in the refusal field."""
    fake = offline(Refusal("I can't help with that request."), BROKEN_SHOP_REPLY)

    with caplog.at_level(logging.ERROR, logger="scanner.interpret"):
        state = agent.scan_repo(BROKEN_SHOP)

    assert len(fake.requests) == 1
    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert any("refused" in record.getMessage() and "I can't help with that request." in record.getMessage()
               for record in caplog.records)


@pytest.mark.parametrize("failure", [
    pytest.param((401, {"error": {"message": "Incorrect API key", "type": "invalid_request_error", "code": "invalid_api_key"}}),
                 id="a-bad-key"),
    pytest.param((400, {"error": {"message": "Invalid parameter", "type": "invalid_request_error", "code": None}}),
                 id="a-bad-request"),
    pytest.param(CutOff('{"personal_data_fields": ['), id="a-reply-cut-off"),
])
def test_a_failure_that_would_repeat_is_not_retried(offline, failure):
    fake = offline(failure, BROKEN_SHOP_REPLY)

    state = agent.scan_repo(BROKEN_SHOP)

    assert len(fake.requests) == 1
    assert state["scan_status"]["tools"]["interpret"] == "failed"


def test_a_secret_a_finder_left_in_stops_the_request_and_never_reaches_the_log(offline, monkeypatch, caplog):
    """The second check (C3, E8). Firing means a finder skipped redact(): nothing is sent, and the log names the place."""
    secret = "AKIA" + "IOSFODNN7EXAMPLE"
    real = storage.find_storage_hints

    def forgets_redact(files):
        hints = real(files)
        for hint in hints:
            if hint["source"] == "app/routes.py":
                hint["signal"] = f'boto3.client("s3", aws_access_key_id="{secret}")'
        return hints

    monkeypatch.setattr(storage, "find_storage_hints", forgets_redact)
    fake = offline(BROKEN_SHOP_REPLY)

    with caplog.at_level(logging.DEBUG):
        state = agent.scan_repo(BROKEN_SHOP)

    assert fake.requests == []
    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert any(record.levelno == logging.ERROR and "storage_hints[3].signal" in record.getMessage()
               for record in caplog.records if record.name == "scanner.interpret")
    assert not any(secret in record.getMessage() for record in caplog.records)


def test_an_unexpected_error_while_labelling_still_returns_the_scan(offline, monkeypatch):
    offline(BROKEN_SHOP_REPLY)
    monkeypatch.setattr(interpret, "_items", lambda state: 1 / 0)

    state = agent.scan_repo(BROKEN_SHOP)

    assert list(state)[:3] == ["repo", "scan_status", "label_basis"]
    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert labels(state) == UNLABELLED


# ---------------------------------------------------------------------------
# label_basis: one constant, set in Python, in every state
# ---------------------------------------------------------------------------

def test_the_model_sets_exactly_three_labels_and_label_basis_marks_its_one_judgment():
    """A decision gate, the user's, not a detail to update in passing.

    A fourth field the model sets must fail here until someone decides whether it labels a finding, as category and
    implication label a line at their own source and line, or is the model's judgment, as data_leaves_country is, and
    so belongs in label_basis. The dropped purpose_guess upgrade would have been such a field.
    """
    assert interpret.LABELS == {"personal_data_fields": "category", "third_party_sdks": "data_leaves_country",
                                "storage_hints": "implication"}
    assert interpret.LABEL_BASIS == LABEL_BASIS


def scanned(path: str, root, offline, monkeypatch):
    if path == "reply accepted":
        offline(BROKEN_SHOP_REPLY)
    elif path == "reply refused":
        offline(reply_where(lambda r: r["third_party_sdks"].pop()))
    elif path == "tracing refusal":
        monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: True)
    return agent.scan_repo(root)


EVERY_PATH = pytest.mark.parametrize("path, fixture", [
    ("no key", BROKEN_SHOP), ("reply accepted", BROKEN_SHOP), ("reply refused", BROKEN_SHOP),
    ("nothing to label", CLEAN_SHOP_JS), ("tracing refusal", BROKEN_SHOP), ("collector failed", None),
], ids=["no-key", "reply-accepted", "reply-refused", "nothing-to-label", "tracing-refusal", "collector-failed"])


@EVERY_PATH
def test_label_basis_is_the_same_constant_on_every_path(path, fixture, offline, monkeypatch, tmp_path):
    state = scanned(path, fixture or tmp_path / "not-a-repo", offline, monkeypatch)

    assert state["label_basis"] == LABEL_BASIS
    assert list(state)[:3] == ["repo", "scan_status", "label_basis"]
    assert list(state["scan_status"]["tools"]) == FINDER_TOOLS + ["interpret"]


def test_label_basis_is_a_copy_so_one_state_cant_change_the_next():
    agent.scan_repo(CLEAN_SHOP_JS)["label_basis"]["third_party_sdks.data_leaves_country"] = "scan_evidence"

    assert agent.scan_repo(CLEAN_SHOP_JS)["label_basis"] == LABEL_BASIS


@EVERY_PATH
def test_unknowns_is_computed_on_every_path(path, fixture, offline, monkeypatch, tmp_path):
    state = scanned(path, fixture or tmp_path / "not-a-repo", offline, monkeypatch)

    # broken_shop, the empty state and a refused scan have no consent evidence; clean_shop_js has a consent flow.
    assert state["unknowns"] == (THREE if fixture is CLEAN_SHOP_JS else ALL_FOUR)


# ---------------------------------------------------------------------------
# unknowns (E10): the fixtures
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("root, expected", [(BROKEN_SHOP, ALL_FOUR), (CLEAN_SHOP, THREE), (CLEAN_SHOP_JS, THREE)],
                         ids=["broken_shop", "clean_shop", "clean_shop_js"])
def test_unknowns_on_the_fixtures(root, expected):
    """Every tool reads ok on all three, so only found decides consent_mechanism (E10, rule a)."""
    assert agent.scan_repo(root)["unknowns"] == expected


# ---------------------------------------------------------------------------
# unknowns (E10): the forced cases, each beside the case that must not force
# ---------------------------------------------------------------------------

def kinds(state: dict) -> set[str]:
    return {item["kind"] for item in state["consent_signals"]["evidence"]}


def test_consent_read_in_part_with_a_kind_lost_forces_consent_mechanism(monkeypatch):
    """clean_shop with consent.py failing on its template: found stays true, but the ui_prompt lines are gone."""
    real = consent.find_consent_signals

    def fails_on_the_template(files):
        if "app/templates/signup.html" in files:
            raise RecursionError("maximum recursion depth exceeded")
        return real(files)

    monkeypatch.setattr(consent, "find_consent_signals", fails_on_the_template)
    state = agent.scan_repo(CLEAN_SHOP)

    assert state["scan_status"]["tools"]["consent_signals"] == "partial"
    assert state["consent_signals"]["found"] is True
    assert "ui_prompt" not in kinds(state)
    assert state["unknowns"] == ALL_FOUR


def test_arabic_consent_lost_to_a_legacy_encoding_forces_consent_mechanism_while_consent_reads_ok(tmp_path):
    """The hard direction: a template saved in Windows-1256 loses its Arabic consent text to U+FFFD, and consent.py,
    which read every file it was given, reports ok. Only the collector's undecodable entry says something was lost."""
    write_bytes(tmp_path, "app/routes.py", b'from flask import abort, request\n\n\ndef signup():\n'
                                           b'    if not request.form.get("consent"):\n        abort(400)\n')
    write_bytes(tmp_path, "models/user.py", b'class Consent(db.Model):\n    __tablename__ = "consents"\n')
    write_bytes(tmp_path, "templates/signup.html",
                '<label><input type="checkbox" name="box"> أوافق على سياسة الخصوصية</label>\n'.encode("cp1256"))

    state = agent.scan_repo(tmp_path)

    assert state["scan_status"]["tools"]["consent_signals"] == "ok"
    assert state["scan_status"]["tools"]["collect_files"] == "partial"
    assert kinds(state) == {"server_check", "storage"}
    assert state["unknowns"] == ALL_FOUR


@pytest.mark.parametrize("skipped, data", [
    pytest.param("app.db", b"SQLite format 3\x00", id="a-committed-sqlite-database"),
    pytest.param("app/templates/signup.html", None, id="an-undecodable-byte-in-the-consent-template"),
])
def test_a_collector_skip_that_costs_no_kind_forces_nothing(tmp_path, skipped, data):
    """clean_shop keeps ui_prompt, server_check and storage, each with its own line, whatever else went unread."""
    root = copy_of(CLEAN_SHOP, tmp_path)
    write_bytes(root, skipped, data if data is not None else (root / skipped).read_bytes() + b"<!-- \xff -->\n")

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collect_files"] == "partial"
    assert kinds(state) >= {"ui_prompt", "server_check", "storage"}
    assert state["unknowns"] == THREE


@pytest.mark.parametrize("skipped, expected", [
    pytest.param("app.db", ALL_FOUR, id="a-file-consent-reads"),
    pytest.param("tests/app.db", THREE, id="test-code"),
    pytest.param("LICENSE", THREE, id="a-legal-file"),
    pytest.param("docs/signup.md", THREE, id="a-documentation-file"),
])
def test_a_collector_skip_forces_consent_mechanism_only_for_a_file_consent_py_reads(tmp_path, skipped, expected):
    """clean_shop_js has no storage line (Known limits), so a kind is missing, and only the file decides."""
    root = copy_of(CLEAN_SHOP_JS, tmp_path)
    write_bytes(root, skipped, b"binary\x00content")

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collect_files"] == "partial"
    assert state["scan_status"]["tools"]["consent_signals"] == "ok"
    assert "storage" not in kinds(state)
    assert state["unknowns"] == expected


@pytest.mark.parametrize("name", ["find_personal_data_fields", "find_third_party_sdks", "find_collection_endpoints",
                                  "find_storage_hints"])
def test_another_tool_failing_forces_nothing(monkeypatch, name):
    """None of the other four finders can show any of the four topics, so their failure can't hide one."""
    def broken(files):
        raise TypeError("'NoneType' object is not iterable")

    monkeypatch.setitem(agent.tool_registry, name, broken)
    state = agent.scan_repo(CLEAN_SHOP_JS)

    assert state["scan_status"]["tools"][agent.CONTRACT_KEYS[name]] == "failed"
    assert state["unknowns"] == THREE


def test_a_route_file_endpoints_py_cant_read_forces_nothing(tmp_path):
    """collection_endpoints' unreadable entry is its own; consent.py read that file."""
    root = copy_of(CLEAN_SHOP_JS, tmp_path)
    write_bytes(root, "app/tokens.py", b'from app.api import bp\n\n\n@bp.route("/tokens", methods=["POST"])\n'
                                       b'def token():\n    return "issued"\n')

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collection_endpoints"] == "partial"
    assert state["unknowns"] == THREE


# ---------------------------------------------------------------------------
# A bundled library is not where the founder's consent code is
# ---------------------------------------------------------------------------

def consent_read(skipped: list[dict]) -> dict:
    """A state whose consent read found a prompt and a server check but no stored record."""
    return {"consent_signals": {"found": True, "searched_for": [],
                                "evidence": [{"kind": "ui_prompt"}, {"kind": "server_check"}]},
            "scan_status": {"tools": {"consent_signals": "ok"}, "skipped": skipped}}


def test_a_bundled_library_skipped_does_not_make_the_consent_read_incomplete():
    from scanner.collect import BUNDLED_SKIP

    bundled = {"tool": "collect_files", "source": "app/static/ckeditor/ckeditor.js",
               "reason": "unreadable: " + BUNDLED_SKIP.format(library="CKEditor")}
    assert interpret.unknowns(consent_read([bundled])) == list(interpret.ALWAYS_UNKNOWN)


def test_unread_code_still_makes_the_consent_read_incomplete():
    unread = {"tool": "collect_files", "source": "app/static/js/app.js",
              "reason": "unreadable: skipped, 300000 bytes is over the 204800-byte limit"}
    assert interpret.unknowns(consent_read([unread])) == [*interpret.ALWAYS_UNKNOWN, "consent_mechanism"]


# ---------------------------------------------------------------------------
# A spent quota: retried like any rate limit, then named for what it is
# ---------------------------------------------------------------------------

SPENT = (429, {"error": {"message": "You exceeded your current quota, please check your plan and billing details.",
                         "type": "insufficient_quota", "param": None, "code": "insufficient_quota"}})
LIMITED = (429, {"error": {"message": "Rate limit reached for requests", "type": "requests", "param": None,
                           "code": "rate_limit_exceeded"}})


def test_a_spent_quota_is_retried_like_any_rate_limit_then_named_plainly(offline, caplog):
    fake = offline(SPENT)

    with caplog.at_level(logging.WARNING, logger="scanner.interpret"):
        state = agent.scan_repo(BROKEN_SHOP)

    assert len(fake.requests) == interpret.MAX_ATTEMPTS
    assert state["scan_status"]["tools"]["interpret"] == "failed" and labels(state) == UNLABELLED
    assert [record.getMessage() for record in caplog.records if record.levelno == logging.ERROR] == [
        f"labelling failed ({interpret.NO_CREDIT}), so category, data_leaves_country and implication stay empty"]
    assert interpret.NO_CREDIT.startswith("the OpenAI account has no credit left")


def test_an_ordinary_rate_limit_that_persists_is_still_named_as_one(offline, caplog):
    offline(LIMITED)

    with caplog.at_level(logging.ERROR, logger="scanner.interpret"):
        agent.scan_repo(BROKEN_SHOP)

    assert "labelling failed (RateLimitError: " in caplog.text and interpret.NO_CREDIT not in caplog.text


@pytest.mark.parametrize("body", [
    pytest.param({"message": "Your project has reached its configured enforced spend limit.",
                  "type": "insufficient_quota", "param": None, "code": "project_spend_limit_exceeded"},
                 id="named-by-its-code"),
    pytest.param({"message": "Your project has reached its configured enforced spend limit.",
                  "type": "project_spend_limit_exceeded", "param": None, "code": None}, id="named-by-its-type"),
])
def test_a_spend_limit_is_retried_like_any_rate_limit_then_named_apart_from_credit(offline, caplog, body):
    """The project's spending limit. OpenAI may type it insufficient_quota as well, and
    it is still the spend limit: the account may hold credit, so it is never called a lack of it."""
    fake = offline((429, {"error": body}))

    with caplog.at_level(logging.WARNING, logger="scanner.interpret"):
        state = agent.scan_repo(BROKEN_SHOP)

    assert len(fake.requests) == interpret.MAX_ATTEMPTS
    assert state["scan_status"]["tools"]["interpret"] == "failed"
    assert [record.getMessage() for record in caplog.records if record.levelno == logging.ERROR] == [
        f"labelling failed ({interpret.SPEND_LIMIT}), so category, data_leaves_country and implication stay empty"]
    assert interpret.SPEND_LIMIT.startswith("the OpenAI project has reached its spending limit")
