"""A failure trace and a recovery trace, offline: the pipeline's own retry and fallback code, meeting a fake OpenAI.

    preflight/.venv/Scripts/python.exe preflight/reliability_demo.py [--quick]

For the presentation: the bootcamp exercise's "failure trace and recovery trace".
Nothing here reaches a network or calls a model, and no OPENAI_API_KEY is needed. Every OpenAI request is answered by
a fake server inside this process -- the real openai client over an httpx MockTransport, as the tests fake it -- and
Agent 3's HTTP call by a fake urlopen. What answers is fake; what retries, logs, recovers and falls back is the
pipeline's own code, unchanged, and each scene's last line is read from what that code returned.

Five scenes:

1. The Reader labels broken_shop. The first request times out, the second is rate-limited, the third answers: two
   retries with growing waits, then the labels are kept.
2. The Reader again, with the service down: three timeouts, then the fallback. The scan is kept, its labels stay
   empty, and scan_status says labelling failed.
3. The Judge on broken_shop's saved Agent 3 state. One point is rate-limited once and then answers; another times out
   on every try and comes back unclear with its severity kept, marked failed; every other point is judged.
4. Agent 3's search call: a timeout, then a rate limit, then an answer, logged as the recovery it is.
5. The OpenAI account out of credit: retried like any rate limit, then said plainly.

--quick skips the waits between retries. Without it the waits are the real ones, so the timestamps show the backoff.
"""

import argparse
import copy
import io
import json
import logging
import sys
import urllib.error
import warnings
from contextlib import contextmanager
from pathlib import Path

import run_scan  # noqa: F401 - first: it imports scanner.agent, whose guard turns LangSmith tracing off (C3)
import httpx
import openai
from tenacity import wait_none

import run_report
from judge import gate, search
from judge.agent import FAILED, run_judge
from scanner import interpret
from scanner.agent import scan_repo

PREFLIGHT = Path(__file__).resolve().parent
BROKEN_SHOP = PREFLIGHT / "test_repos" / "broken_shop"
SAVED_AGENT_3_STATE = PREFLIGHT.parent / "evaluation" / "inputs" / "fourth" / "broken_shop.agent3.json"
EMBEDDINGS_URL = "https://api.openai.com/v1/embeddings"

# The Judge's two scripted points; every other point answers at once.
RATE_LIMITED_ONCE = "email at models/user.py:10"
NEVER_ANSWERS = "national_id at models/user.py:12"

TIMEOUT, RATE_LIMIT, NO_CREDIT = "timeout", "rate limit", "no credit"
ERRORS = {
    RATE_LIMIT: {"message": "Rate limit reached for requests", "type": "requests", "param": None,
                 "code": "rate_limit_exceeded"},
    NO_CREDIT: {"message": "You exceeded your current quota, please check your plan and billing details.",
                "type": "insufficient_quota", "param": None, "code": "insufficient_quota"},
}


# ---------------------------------------------------------------------------
# The fake OpenAI server
# ---------------------------------------------------------------------------

class FakeOpenAI:
    """An OpenAI endpoint inside this process, answering each request from a script.

    ``scripts`` maps a name to its steps, and ``which(payload)`` names the script a request follows, so the Judge's
    points can each have their own. A step is TIMEOUT, RATE_LIMIT, NO_CREDIT, or a function that writes the model's
    reply from what was asked. A script's last step repeats.
    """

    def __init__(self, scripts: dict, which=lambda payload: "all"):
        self.scripts, self.which = scripts, which
        self.asked: dict[str, int] = {}

    def client(self) -> openai.OpenAI:
        return openai.OpenAI(api_key="demo-not-a-key", base_url="https://openai.invalid/v1", max_retries=0,
                             http_client=httpx.Client(transport=httpx.MockTransport(self.answer)))

    def answer(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(json.loads(request.content)["messages"][-1]["content"])
        name = self.which(payload)
        steps = self.scripts.get(name, self.scripts["all"])
        self.asked[name] = self.asked.get(name, 0) + 1
        step = steps[min(self.asked[name], len(steps)) - 1]
        if step == TIMEOUT:
            raise httpx.ReadTimeout("the fake server didn't answer in time", request=request)
        if step in ERRORS:
            return httpx.Response(429, json={"error": ERRORS[step]})
        return httpx.Response(200, json={
            "id": "demo", "object": "chat.completion", "created": 0, "model": "gpt-5.6-luna (the fake server)",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": json.dumps(step(payload)), "refusal": None}}]})


def labels(payload: dict) -> dict:
    """The Reader's reply: a label for exactly the findings sent, as C1 requires. The labels are the fake's own."""
    def entry(item: dict, name: str, value: str) -> dict:
        return {"id": item["id"], "source": item["source"], "line": item["line"], name: value}
    return {
        "personal_data_fields": [entry(field, "category",
                                       "sensitive_identifier" if "national" in field["field"] else "identifier")
                                 for field in payload["personal_data_fields"]],
        "third_party_sdks": [entry(sdk, "data_leaves_country", "likely") for sdk in payload["third_party_sdks"]],
        "storage_hints": [entry(hint, "implication", "This line names where the data is kept.")
                          for hint in payload["storage_hints"]],
    }


def judgment(payload: dict) -> dict:
    """The Judge's reply for one point: every article sent applies, and the point stays unclear."""
    return {"articles": [{"id": article["id"], "applies": True, "why": "The fake server keeps every article."}
                         for article in payload["articles"]],
            "verdict": "unclear", "summary": "The fake server judged this point.",
            "unclear_because": ["The fake server cannot settle it."]}


# ---------------------------------------------------------------------------
# The scenes
# ---------------------------------------------------------------------------

def scene_1_the_reader_recovers() -> None:
    title("1. The Reader labels broken_shop: a timeout, a rate limit, then an answer")
    fake = FakeOpenAI({"all": [TIMEOUT, RATE_LIMIT, labels]})
    with patched(interpret, "make_client", fake.client):
        state = scan_repo(BROKEN_SHOP)
    labelled = sum(bool(field["category"]) for field in state["personal_data_fields"])
    result(f"{fake.asked['all']} requests; labelling {state['scan_status']['tools']['interpret']}; "
           f"{labelled} of {len(state['personal_data_fields'])} fields labelled: recovered")


def scene_2_the_reader_falls_back() -> None:
    title("2. The Reader again, with the service down: every request times out")
    fake = FakeOpenAI({"all": [TIMEOUT]})
    with patched(interpret, "make_client", fake.client):
        state = scan_repo(BROKEN_SHOP)
    found = sum(len(state[key]) for key in ("personal_data_fields", "third_party_sdks", "storage_hints"))
    labelled = sum(bool(field["category"]) for field in state["personal_data_fields"])
    result(f"{fake.asked['all']} requests; labelling {state['scan_status']['tools']['interpret']}; the scan is kept, "
           f"{found} findings, {labelled} labelled: the fallback")


def scene_3_the_judge_loses_one_point() -> None:
    title("3. The Judge: one point is rate-limited once, one never answers, the rest answer at once")
    state = json.loads(SAVED_AGENT_3_STATE.read_text(encoding="utf-8"))
    fake = FakeOpenAI({"all": [judgment], RATE_LIMITED_ONCE: [RATE_LIMIT, judgment], NEVER_ANSWERS: [TIMEOUT]},
                      which=lambda payload: payload["point"]["finding_ref"])
    with patched(gate, "make_client", fake.client):
        judged = run_judge(copy.deepcopy(state), searching_off=True)
    statuses = judged["judge_status"]["points"]
    lost = next(finding for finding in judged["findings"] if finding["finding_ref"] == NEVER_ANSWERS)
    result(f"{len(statuses)} points: {sum(status != FAILED for status in statuses.values())} judged, "
           f"{sum(status == FAILED for status in statuses.values())} failed. The failed one, {NEVER_ANSWERS}, is "
           f"{lost['verdict']} at {lost['severity']}, its severity kept: the fallback costs that point alone")


def scene_4_agent_3_recovers() -> None:
    title("4. Agent 3's search call: a timeout, a rate limit, then an answer")
    from rag import embeddings

    replies = [TimeoutError("the fake server didn't answer in time"),
               urllib.error.HTTPError(EMBEDDINGS_URL, 429, "Too Many Requests", {"Retry-After": "1"},
                                      io.BytesIO(json.dumps({"error": ERRORS[RATE_LIMIT]}).encode())),
               json.dumps({"data": [{"index": 0, "embedding": [0.6, 0.8]}], "usage": {"total_tokens": 4}}).encode()]
    asked = []

    def urlopen(request, timeout):
        asked.append(request)
        reply = replies[len(asked) - 1]
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)

    with patched(embeddings.urllib.request, "urlopen", urlopen):
        answer = embeddings.post_json(EMBEDDINGS_URL, {"input": ["a query"], "model": "text-embedding-3-large"},
                                      "demo-not-a-key")
    result(f"{len(asked)} requests; an embedding of {len(answer['data'][0]['embedding'])} numbers came back: "
           f"recovered")


def scene_5_no_credit_left() -> None:
    title("5. The OpenAI account out of credit: insufficient_quota to every request")
    fake = FakeOpenAI({"all": [NO_CREDIT]})
    with patched(interpret, "make_client", fake.client):
        state = scan_repo(BROKEN_SHOP)
    result(f"{fake.asked['all']} requests, retried as any rate limit is; labelling "
           f"{state['scan_status']['tools']['interpret']}, and the log says why in plain words")


SCENES = (scene_1_the_reader_recovers, scene_2_the_reader_falls_back, scene_3_the_judge_loses_one_point,
          scene_4_agent_3_recovers, scene_5_no_credit_left)


# ---------------------------------------------------------------------------
# Running it
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reliability_demo.py", description="Show the pipeline's retries, recoveries "
                                     "and fallbacks against a fake OpenAI, offline.")
    parser.add_argument("--quick", action="store_true", help="skip the waits between retries")
    args = parser.parse_args(argv)

    out = sys.stdout
    handler = logging.StreamHandler(out)
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s",
                                           datefmt="%H:%M:%S"))
    root = logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    rag_level = logging.getLogger("rag").level
    try:
        with warnings.catch_warnings(), quick(args.quick), patched(warnings, "formatwarning", brief):
            run_report.agent_3_in_the_log()            # Agent 3's retries into the log, as run_report.py sends them
            for scene in SCENES:
                scene()
        out.write("\nEvery request above was answered inside this process: no network, and no model was called.\n")
    finally:
        logging.captureWarnings(False)
        logging.getLogger("rag").setLevel(rag_level)
        root.removeHandler(handler)
        root.setLevel(level)
    return 0


def brief(message, category, filename, lineno, line=None) -> str:
    """A warning as one log line, where it was raised and what it says, without the source line Python adds."""
    return f"{Path(filename).name}:{lineno}: {message}"


def title(text: str) -> None:
    sys.stdout.write(f"\n=== {text}\n")
    sys.stdout.flush()


def result(text: str) -> None:
    sys.stdout.write(f"--- {text}\n")
    sys.stdout.flush()


@contextmanager
def patched(owner, name: str, value):
    """``owner.name`` replaced for the length of the block, and put back after it."""
    before = getattr(owner, name)
    setattr(owner, name, value)
    try:
        yield
    finally:
        setattr(owner, name, before)


@contextmanager
def quick(on: bool):
    """With --quick, no wait between retries: tenacity's for the OpenAI calls, and Agent 3's sleep."""
    if not on:
        yield
        return
    from rag import embeddings
    with patched(interpret, "RETRY_WAIT", wait_none()), patched(gate, "RETRY_WAIT", wait_none()), \
            patched(search, "RETRY_WAIT", wait_none()), patched(embeddings.time, "sleep", lambda seconds: None):
        yield


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
