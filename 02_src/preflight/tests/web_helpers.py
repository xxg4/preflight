"""States and answers the web layer's test files share: broken_shop's saved run, cut at each agent's keys.

The run is one the evaluation saved (evaluation/runs/fourth), so every agent's output in it is a real one. A test that
needs Agent 1 or Agent 3 to answer takes that agent's keys from it, rather than scanning or searching.
"""

import copy
import json
import time

from clarify.agent import AGENT_1_KEYS
from judge_helpers import EVALUATION

SAVED = EVALUATION / "runs" / "fourth" / "broken_shop" / "1.json"
AGENT_3_KEYS = ("legal_points", "legal_matches", "legal_unmatched", "legal_definitions", "legal_retrieval")
URL = "https://github.com/founder/broken_shop"
COMMIT = "c0ffee" * 6 + "c0ff"
GIT = "C:/Program Files/Git/cmd/git.exe"


def saved() -> dict:
    return json.loads(SAVED.read_text(encoding="utf-8"))


def scanned(run: dict) -> dict:
    """Agent 1's part of a saved run, as scan_target returns it for a URL."""
    state = {key: copy.deepcopy(run[key]) for key in AGENT_1_KEYS}
    state["repo"]["commit_sha"] = COMMIT
    return state


def with_keys(state: dict, run: dict, keys: tuple) -> dict:
    """The state with one agent's keys appended from the saved run, as that agent would append them."""
    return {**state, **{key: copy.deepcopy(run[key]) for key in keys}}


def given(run: dict) -> dict:
    """The founder's recorded answers, in the shape the page sends them."""
    answers = {}
    for answer in run["answers"]:
        for part in answer["parts"]:
            if part["status"] == "answered":
                answers.setdefault(answer["question_id"], {})[part["part_id"]] = {"choice": part["choice"],
                                                                                  "text": part["text"]}
    return answers


def wait_for(condition, seconds: float = 10.0) -> None:
    """Wait for a job on its own thread to get somewhere, failing the test if it never does."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the job never got there"
        time.sleep(0.01)
