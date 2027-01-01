"""Hand-run live check: label the three fixtures with the real model and compare with EXPECTED.md. pytest never runs it.

Run from the repo root, with OPENAI_API_KEY set:
    preflight/.venv/Scripts/python.exe preflight/tests/check_live_labels.py [RUNS]

It sends the fixtures' redacted findings to OpenAI (OpenAI direct, gpt-5.6-luna), so it costs a little and needs the
network: that's why it isn't a test. Each fixture is scanned RUNS times (default 3). EXPECTED.md, Conventions, "Live
labels" explains the split this follows. For every run it checks:

- interpret is ok, and clean_shop_js, with nothing to label, makes no request.
- the raw reply: every id sent comes back exactly once, with its source and line unchanged.
- nothing in the state changed but the three labels, compared with the same scan made without a key.
- every category, data_leaves_country and implication is an allowed value (implication: text that isn't empty).
- category and implication against EXPECTED.md's LLM labels rows, accepted alternatives included.
- data_leaves_country is printed and never compared: label_basis marks it as the model's judgment, not evidence.

It prints the model each reply reports, because gpt-5.6-luna has no dated snapshot and could change behind the name.
Exit code 1 on any failure.
"""

import copy
import json
import logging
import os
import sys
from pathlib import Path

PREFLIGHT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PREFLIGHT))

from scanner import agent  # noqa: E402 - first, so the LangSmith tracing guard is in place before LangChain loads
from scanner import collect, interpret  # noqa: E402

FIXTURES = PREFLIGHT / "test_repos"

# From EXPECTED.md, each fixture's LLM labels table, by (source, line). category: the values accepted.
EXPECTED_CATEGORY = {
    "broken_shop": {("models/user.py", 10): {"identifier"}, ("models/user.py", 11): {"identifier"},
                    ("models/user.py", 12): {"sensitive_identifier"}, ("models/user.py", 13): {"identifier", "other"}},
    "clean_shop": {("models/user.py", 12): {"identifier"}},
}
# implication: which side of the border the line puts the data. The prompt asks for "the data stays in Saudi Arabia" or
# "the data is held outside Saudi Arabia", so a claim is read from those phrases.
EXPECTED_IMPLICATION = {
    "broken_shop": {(".env.example", 4): "outside", (".env.example", 5): "outside", ("app/routes.py", 15): "outside"},
    "clean_shop": {(".env.example", 6): "inside", (".env.example", 7): "inside"},
}
STAYS_INSIDE = ("stays in saudi arabia", "stays in the kingdom", "remains in saudi arabia")
HELD_OUTSIDE = ("outside saudi arabia", "outside the kingdom", "leaves saudi arabia", "leaves the kingdom")


class Replies:
    """Wraps interpret.make_client, keeping each raw reply the API returns before interpret.py checks it."""

    def __init__(self):
        self.seen: list[dict] = []
        self.real = interpret.make_client

    def make_client(self):
        client = self.real()
        completions = client.chat.completions
        create = completions.create

        def recorded(**kwargs):
            completion = create(**kwargs)
            choice = completion.choices[0]
            self.seen.append({"model": completion.model, "finish_reason": choice.finish_reason,
                              "content": choice.message.content, "refusal": choice.message.refusal})
            return completion

        completions.create = recorded
        if client.chat.completions.create is not recorded:
            raise SystemExit("couldn't record the model's replies, so nothing was checked")
        return client


def without_labels(state: dict) -> dict:
    blank = copy.deepcopy(state)
    for key, name in interpret.LABELS.items():
        for finding in blank[key]:
            finding[name] = ""
    blank["scan_status"]["tools"].pop("interpret", None)
    return blank


def unlabelled_scan(root: Path) -> dict:
    """The same scan without a key, so labelling fails and every label stays empty."""
    key = os.environ.pop("OPENAI_API_KEY")
    try:
        return agent.scan_repo(root)
    finally:
        os.environ["OPENAI_API_KEY"] = key


def check_run(name: str, root: Path, baseline: dict, replies: Replies, errors: list[str]) -> list[str]:
    problems = []
    before = len(replies.seen)
    state = agent.scan_repo(root)
    new = replies.seen[before:]
    for reply in new:
        print(f"    reply from {reply['model']} (finish_reason {reply['finish_reason']})")
    if state["scan_status"]["tools"]["interpret"] != "ok":
        problems.append(f"interpret is {state['scan_status']['tools']['interpret']}: {' | '.join(errors) or 'no reason logged'}")
    labelled = any(baseline[key] for key in interpret.LABELS)
    if not labelled:
        if new:
            problems.append(f"{len(new)} request(s) made with nothing to label")
        return problems
    if not new:
        return problems + ["no reply was recorded"]

    items = interpret._items(baseline)
    try:
        reply = json.loads(new[-1]["content"])
    except (TypeError, ValueError):
        return problems + [f"the last reply isn't JSON (refusal: {new[-1]['refusal']!r})"]
    for key, label in interpret.LABELS.items():
        sent, returned = items[key], reply.get(key, [])
        ids = sorted(entry.get("id") for entry in returned)
        if ids != list(range(len(sent))):
            problems.append(f"{key}: ids came back as {ids}, not each of 0..{len(sent) - 1} once")
            continue
        for entry in returned:
            original = sent[entry["id"]]
            if (entry.get("source"), entry.get("line")) != (original["source"], original["line"]):
                problems.append(f"{key}[{entry['id']}]: came back as {entry.get('source')}:{entry.get('line')}, "
                                f"sent as {original['source']}:{original['line']}")

    if without_labels(state) != without_labels(baseline):
        problems.append("something besides the three labels differs from the scan made without a key")

    allowed = interpret.ALLOWED
    for finding in state["personal_data_fields"]:
        where, value = (finding["source"], finding["line"]), finding["category"]
        if value not in allowed["category"]:
            problems.append(f"category {value!r} at {where[0]}:{where[1]} isn't an allowed value")
        elif where in EXPECTED_CATEGORY.get(name, {}) and value not in EXPECTED_CATEGORY[name][where]:
            problems.append(f"category at {where[0]}:{where[1]} is {value!r}; EXPECTED.md accepts "
                            f"{sorted(EXPECTED_CATEGORY[name][where])}")
    for sdk in state["third_party_sdks"]:
        value = sdk["data_leaves_country"]
        print(f"    data_leaves_country {sdk['package']}: {value!r} (logged, not compared)")
        if value not in allowed["data_leaves_country"]:
            problems.append(f"data_leaves_country {value!r} for {sdk['package']} isn't an allowed value")
    for hint in state["storage_hints"]:
        where, text = (hint["source"], hint["line"]), hint["implication"]
        if not isinstance(text, str) or not text.strip():
            problems.append(f"implication at {where[0]}:{where[1]} is empty")
            continue
        side = EXPECTED_IMPLICATION.get(name, {}).get(where)
        lowered = text.lower()
        says_inside, says_outside = any(p in lowered for p in STAYS_INSIDE), any(p in lowered for p in HELD_OUTSIDE)
        if side == "inside" and (not says_inside or says_outside):
            problems.append(f"implication at {where[0]}:{where[1]} should say the data stays in Saudi Arabia: {text!r}")
        if side == "outside" and (not says_outside or says_inside):
            problems.append(f"implication at {where[0]}:{where[1]} should say the data is held outside: {text!r}")
    return problems


def main(runs: int) -> int:
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set, so nothing was sent and nothing was checked.")
        return 1
    replies = Replies()
    interpret.make_client = replies.make_client
    errors: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.ERROR:
                errors.append(record.getMessage())

    logging.getLogger("scanner.interpret").addHandler(Collect())
    logging.getLogger("scanner").setLevel(logging.CRITICAL + 1)  # the baseline scan's expected failure isn't news

    failures = 0
    for name in ("broken_shop", "clean_shop", "clean_shop_js"):
        root = FIXTURES / name
        baseline = unlabelled_scan(root)
        logging.getLogger("scanner").setLevel(logging.WARNING)
        for run in range(1, runs + 1):
            errors.clear()
            print(f"== {name}, run {run} of {runs}")
            problems = check_run(name, root, baseline, replies, errors)
            for problem in problems:
                print(f"    FAIL: {problem}")
            print("    ok" if not problems else f"    {len(problems)} problem(s)")
            failures += len(problems)
        logging.getLogger("scanner").setLevel(logging.CRITICAL + 1)
    print(f"\n{failures} problem(s) across {runs} run(s) per fixture")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 3))
