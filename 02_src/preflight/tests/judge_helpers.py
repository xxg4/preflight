"""Paths, states and the offline client the Agent 4 test files share.

Nothing here reaches OpenAI. conftest.py removes OPENAI_API_KEY for every test, and a test that needs a reply gives
the real openai client an httpx MockTransport, so the SDK builds the request and parses the reply exactly as it would
online -- the same arrangement test_interpret.py uses for Agent 1's one call.

The states are the ones Agent 3 saved, which already carry all seventeen keys of Agents 1, 2 and 3. Expected values
stay in each test file, copied from EXPECTED_VERDICTS.md, which was signed before any of Agent 4 was written.
"""

import json
from pathlib import Path

import httpx
import openai
import pytest
from tenacity import wait_none

from judge import gate

PROJECT = Path(__file__).resolve().parent.parent
REPO = PROJECT.parent
SCORED = REPO / "agent3" / "tests" / "fixtures" / "scored"
# The evaluation evidence, the signed keys among it, lives in evaluation/.
EVALUATION = REPO / "evaluation"
KEY_JSON = EVALUATION / "keys" / "expected_verdicts.json"
KEY_MARKDOWN = EVALUATION / "keys" / "EXPECTED_VERDICTS.md"

REPOS = ("broken_shop", "clean_shop", "flask_o_shop")


def load_state(name: str) -> dict:
    """One of Agent 3's saved states, as Agent 4 receives it."""
    return json.loads((SCORED / f"{name}.agent3.json").read_text(encoding="utf-8"))


def answer_key() -> dict:
    return json.loads(KEY_JSON.read_text(encoding="utf-8"))


def expected(name: str) -> dict[str, dict]:
    """{finding_ref: the key's row for it} for one repo."""
    return {point["finding_ref"]: point for point in answer_key()["repos"][name]["points"]}


def matches_for(state: dict, finding_ref: str) -> list[dict]:
    found = [match for match in state["legal_matches"] if match["finding_ref"] == finding_ref]
    return sorted(found, key=lambda match: match.get("rank", 0))


def points_of(state: dict) -> dict[str, dict]:
    return {point["finding_ref"]: point for point in state["legal_points"]}


# ---------------------------------------------------------------------------
# A reply the model could give
# ---------------------------------------------------------------------------

def reply(matches: list[dict], *, applies=True, verdict: str = "unclear", summary: str = "Your code does this.",
          because: list[str] | None = None, why: str = "It states a duty that binds here.") -> dict:
    """A well-formed judgment of these matches.

    ``applies`` is True for all, False for none, or a set of the citation displays that apply, so a test can say
    which articles the gate keeps without writing the whole reply out.
    """
    def keeps(match: dict) -> bool:
        if isinstance(applies, bool):
            return applies
        return match["display"] in applies or match["id"] in applies
    return {
        "articles": [{"id": match["id"], "applies": keeps(match),
                      "why": why if keeps(match) else "It is about something this point is not."}
                     for match in matches],
        "verdict": verdict,
        "summary": summary,
        "unclear_because": (because if because is not None else ["The evidence does not settle it."]) \
            if verdict == "unclear" else [],
    }


def completion(content, finish_reason: str = "stop", refusal=None, model: str = "gpt-5.6-luna") -> dict:
    return {"id": "chatcmpl-test", "object": "chat.completion", "created": 0, "model": model,
            "choices": [{"index": 0, "finish_reason": finish_reason,
                         "message": {"role": "assistant", "content": content, "refusal": refusal}}]}


class CutOff:
    """A reply the model stopped writing before it finished."""

    def __init__(self, content: str, finish_reason: str = "length"):
        self.content, self.finish_reason = content, finish_reason


class Refusal:
    """A strict-schema refusal: no content, and the model's reason in the refusal field."""

    def __init__(self, reason: str):
        self.reason = reason


class OfflineJudge:
    """The real openai client over a MockTransport, answering each point from what the test scripted for it.

    Scripted by finding_ref, because run_judge asks about one point per request and a test that says which point it
    is talking about reads better than one that counts requests. ``default`` answers any point the test did not
    script. A reply is the JSON value the model returns, a string of raw content, a CutOff, a Refusal, a
    (status, body) pair, or an httpx exception class to raise.
    """

    def __init__(self, default=None, **by_ref):
        self.default = default
        self.by_ref = by_ref
        self.requests: list[dict] = []
        self.payloads: list[dict] = []

    def client(self) -> openai.OpenAI:
        return openai.OpenAI(api_key="sk-test-not-a-key", base_url="https://openai.invalid/v1", max_retries=0,
                             http_client=httpx.Client(transport=httpx.MockTransport(self.answer)))

    def payload_for(self, finding_ref: str) -> dict:
        return next(payload for payload in self.payloads
                    if (payload.get("point") or payload.get("finding") or {}).get("finding_ref")
                    == finding_ref)

    def answer(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        payload = json.loads(body["messages"][-1]["content"])
        self.payloads.append(payload)
        # The gate sends "point"; the re-search loop's query call sends "finding". Either names it.
        named = payload.get("point") or payload.get("finding") or {}
        ref = named.get("finding_ref", "")
        scripted = self.by_ref.get(_slug(ref), self.default)
        # An exception class is callable too, so it is checked for before a reply builder is called.
        if isinstance(scripted, type) and issubclass(scripted, httpx.TransportError):
            raise scripted("offline test failure", request=request)
        if callable(scripted):
            scripted = scripted(payload)
        if isinstance(scripted, tuple):
            status, error = scripted
            return httpx.Response(status, json=error)
        if isinstance(scripted, CutOff):
            return httpx.Response(200, json=completion(scripted.content, scripted.finish_reason))
        if isinstance(scripted, Refusal):
            return httpx.Response(200, json=completion(None, refusal=scripted.reason))
        return httpx.Response(200, json=completion(scripted if isinstance(scripted, str)
                                                   else json.dumps(scripted)))


def _slug(finding_ref: str) -> str:
    """A finding_ref as a keyword argument name, so a test can script one without quoting a path and a line."""
    return "".join(character if character.isalnum() else "_" for character in finding_ref)


def slug(finding_ref: str) -> str:
    return _slug(finding_ref)


def applies_to_all(payload: dict) -> dict:
    """The default reply: every article applies, and the point is unclear."""
    return {"articles": [{"id": article["id"], "applies": True, "why": "It binds here."}
                         for article in payload["articles"]],
            "verdict": "unclear", "summary": "Your code does this.",
            "unclear_because": ["The evidence does not settle it."]}


@pytest.fixture
def offline(monkeypatch):
    """offline(default=..., **by_ref) gives the gate an OfflineJudge answering from that script, and returns it."""
    monkeypatch.setattr(gate, "RETRY_WAIT", wait_none())

    def install(default=applies_to_all, **by_ref) -> OfflineJudge:
        fake = OfflineJudge(default, **by_ref)
        monkeypatch.setattr(gate, "make_client", fake.client)
        return fake

    return install


def query_reply(query: str = "controller duties to keep personal data secure and to limit what it collects",
                needs: str = "an article about protecting stored personal data") -> dict:
    """What the re-search loop's query call comes back with."""
    return {"query": query, "needs": needs}
