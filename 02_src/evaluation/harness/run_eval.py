"""Stage 6: run Agent 4 and Agent 5 five times on each repo and report the spread. Hand-run, never under pytest.

    preflight/.venv/Scripts/python.exe evaluation/harness/run_eval.py --label after              run 5 and report
    preflight/.venv/Scripts/python.exe evaluation/harness/run_eval.py --label after --score      report from saved runs
    preflight/.venv/Scripts/python.exe evaluation/harness/run_eval.py --label after --against before
                                                                                             the same, beside "before"
    preflight/.venv/Scripts/python.exe evaluation/harness/run_eval.py --label fourth --score --rescore
                                                                                             re-scored, see below

**It changes nothing.** It measures Agent 4, Agent 5 and the signed key as they are, from the three saved Agent 3
states. Five runs rather than one because the model is not deterministic at temperature 0: two runs of the same
input on 2026-09-22 disagreed about which points the gate emptied, so a single sample would be a number nobody
could act on.

Every run is saved under ``evaluation/runs/<label>/<repo>/<n>.json`` before anything is scored, so the report regenerates
from the record and a rerun costs nothing. That is Agent 3's rule, inherited: the saved state is the record. A label
names one measured system -- ``before`` is the system as first measured, ``after`` the system adjusted in response
to that measurement -- and the two are never mixed in one folder.

It needs OPENAI_API_KEY and the union venv C4' describes. Five runs over three repos is about two hundred requests.

``--inputs FOLDER`` starts every run from ``FOLDER/<repo>.agent3.json`` instead of the scored states. The fourth
measurement uses ``evaluation/inputs/fourth``, which ``rebuild_inputs.py`` writes: the same states with their evidence
rebuilt by today's code and their search held as recorded, because the scored states never carried an Agent 3
change made after them (2026-09-23).

``--rescore`` scores the saved runs re-rated under the severity rule the user adopted on 2026-09-23 (``rescore.py``):
every verdict is the saved run's, and only severity and Agent 5's output are regenerated, in Python, with no model
call. It is a re-score, not a measurement, and its report says so first. It needs ``--score``, because a new run is
made under today's rule anyway.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# This file lives in evaluation/harness/, beside the runs and keys it reads (moved from preflight/eval/ on
# 2026-09-25). PROJECT is preflight/, where the agents live.
EVALUATION = Path(__file__).resolve().parent.parent
PROJECT = EVALUATION.parent / "preflight"
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(PROJECT / "tests"))
sys.path.insert(0, str(EVALUATION))

from advise import agent as advisor                         # noqa: E402
from harness import rescore, score                             # noqa: E402
from judge import agent as judge                            # noqa: E402
from judge_helpers import answer_key, load_state            # noqa: E402

RUNS_DIR = EVALUATION / "runs"
REPOS = ("broken_shop", "clean_shop", "flask_o_shop")
DEFAULT_RUNS = 5
MARKS = (score.RIGHT, score.DEFENSIBLE, score.WRONG)


# ---------------------------------------------------------------------------
# Making and loading runs
# ---------------------------------------------------------------------------

def make_runs(label: str, name: str, how_many: int, inputs: Path | None = None) -> None:
    folder = RUNS_DIR / label / name
    folder.mkdir(parents=True, exist_ok=True)
    start = (json.loads((inputs / f"{name}.agent3.json").read_text(encoding="utf-8")) if inputs
             else load_state(name))
    for number in range(1, how_many + 1):
        path = folder / f"{number}.json"
        if path.is_file():
            print(f"  {label}/{name} run {number}: already saved", flush=True)
            continue
        state = advisor.run_advisor(judge.run_judge(start))
        path.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
        counted = state["judge_status"]["searches"]
        print(f"  {label}/{name} run {number}: {state['verdict']!r}, {counted['attempts']} search attempt(s)",
              flush=True)


def saved(label: str, name: str, how_many: int, rescored: bool = False) -> list[dict]:
    runs = []
    for number in range(1, how_many + 1):
        path = RUNS_DIR / label / name / f"{number}.json"
        if path.is_file():
            run = json.loads(path.read_text(encoding="utf-8"))
            runs.append(rescore.rescore(run) if rescored else run)
    return runs


# ---------------------------------------------------------------------------
# Every number the report prints, for one label
# ---------------------------------------------------------------------------

def metrics(label: str, how_many: int, rescored: bool = False) -> dict:
    key = answer_key()["repos"]
    runs = {name: saved(label, name, how_many, rescored) for name in REPOS}
    labels = {name: score.labels_for(name) for name in REPOS}
    keyed = {name: {point["finding_ref"]: point for point in key[name]["points"]} for name in REPOS}
    found: dict = {"label": label, "runs": {name: len(runs[name]) for name in REPOS}, "rescored": rescored}

    found["stability"] = {name: score.verdict_stability(runs[name], key[name]["launch_verdict"]) for name in REPOS}
    found["false_all_clear"] = {name: score.false_all_clear(runs[name], key[name]["launch_verdict"])
                                for name in REPOS}
    found["flips"] = {name: score.flips(runs[name]) for name in REPOS}
    found["points"] = sum(len(score.findings_of(runs[name][0])) for name in REPOS if runs[name])
    found["emptied"] = {name: _emptied(runs[name]) for name in REPOS}

    found["accuracy"] = {}
    found["danger"] = {"satisfied_where_key_says_violated": [], "violated_where_key_says_satisfied": []}
    for name in REPOS:
        scored = [score.accuracy(run, keyed[name]) for run in runs[name]]
        found["accuracy"][name] = {
            "points": scored[0]["points"] if scored else 0,
            "exact": [100 * one["exact"] / one["points"] for one in scored],
            "verdict": [100 * one["verdict"] / one["points"] for one in scored]}
        for direction in found["danger"]:
            found["danger"][direction] += [f"{name}: {ref}" for one in scored for ref in one[direction]]

    found["gate"] = {}
    for where, names in (("test", score.TEST_REPOS), ("dev", (score.DEV_REPO,))):
        rates = []
        for number in range(how_many):
            pooled = {place: {mark: 0 for mark in MARKS} for place in ("delivered", "kept", "dropped")}
            for name in names:
                if number >= len(runs[name]):
                    continue
                counts = score.gate(runs[name][number], labels[name], score.curated_points(runs[name][number]))
                for place in pooled:
                    for mark in MARKS:
                        pooled[place][mark] += counts[place][mark]
            rates.append(score.gate_rates(pooled))
        found["gate"][where] = rates

    loop = {"points_retried": 0, "points_rescued": 0, "attempts": 0, "refused": [], "added": []}
    for name in REPOS:
        one = score.rescues(runs[name], labels[name])
        for count in ("points_retried", "points_rescued", "attempts"):
            loop[count] += one[count]
        loop["refused"] += one["refused"]
        loop["added"] += [dict(entry, repo=name) for entry in one["added"]]
    loop["marks"] = {mark: sum(1 for entry in loop["added"] if entry["mark"] == mark) for mark in MARKS}
    found["loop"] = loop

    found["over_caution"] = {name: score.over_caution(runs[name], keyed[name]) for name in REPOS}
    return found


def _emptied(runs: list[dict]) -> dict[str, int]:
    """{finding_ref: how many runs the gate emptied it in}. A rescue hides this from the flip table."""
    counted: dict[str, int] = {}
    for run in runs:
        for finding in run["findings"]:
            if finding["searched_again"]:
                counted[finding["finding_ref"]] = counted.get(finding["finding_ref"], 0) + 1
    return counted


# ---------------------------------------------------------------------------
# Printing, one label or two side by side
# ---------------------------------------------------------------------------

def band(values: list) -> str:
    found = score.spread(values)
    if found["mean"] is None:
        return "—"
    if round(found["low"], 1) == round(found["high"], 1):
        return f"{found['mean']}%"
    return f"{found['mean']}%  ({round(found['low'], 1)}–{round(found['high'], 1)})"


def pair(now: str, was: str | None, width: int = 26) -> str:
    return f"{now:<{width}}" if was is None else f"{now:<{width}} was {was}"


def report(now: dict, was: dict | None = None) -> None:
    n = max(now["runs"].values())
    print("\n" + "=" * 96)
    head = f"AGENT 4 AND 5 · {n} runs a repo · label {now['label']!r}"
    if was:
        head += f", beside {was['label']!r}"
    print(head)
    print("=" * 96)
    if now.get("rescored"):
        print("\n  RE-SCORED, NOT MEASURED. Every verdict, article and fact to confirm is the saved run's. Severity was"
              " re-rated in\n  Python under the rule the user adopted on 2026-09-23, and Agent 5 was run again; no"
              " model was called.\n  It is scored against the key as corrected that day, where clean_shop point 7"
              " is medium, not low.\n  A better number here is a change of rule and key, not better judging.")
    if was:
        # Written once for after-beside-before, this said "the system as first measured" beside any label; the note now
        # names the two labels and sends the reader to what each one measured (2026-09-23).
        print(f"\n  'was' is label {was['label']!r}; the numbers without it are label {now['label']!r}. Each label is a"
              " different measured\n  system, and evaluation/runs/README.md says what each one measured and what changed"
              " between them: they are\n  never independent samples of one system.")

    # 1
    print("\n1. LAUNCH-VERDICT STABILITY  (what a founder reads first)\n")
    print(f"   {'repo':<14} {'keyed verdict':<24} {'matched':<12}{'was':<10} what else was said")
    for name in REPOS:
        s, w = now["stability"][name], (was or {}).get("stability", {}).get(name)
        other = ", ".join(f"{v} ×{t}" for v, t in s["seen"].items() if v != s["keyed"]) or "—"
        print(f"   {name:<14} {s['keyed']:<24} {s['matched']}/{s['of']:<10}"
              f"{(str(w['matched']) + '/' + str(w['of'])) if w else '':<10} {other}")

    # 1a
    print('\n1a. THE FALSE ALL-CLEAR  ("No major issues found" where the key says otherwise; counted on its own,'
          ' must be 0)\n')
    for name in REPOS:
        f, w = now["false_all_clear"][name], (was or {}).get("false_all_clear", {}).get(name)
        print(f"   {name:<14} keyed {f['keyed']!r:<26} {score.false_all_clear_line(f)}"
              + (f"   (was {score.false_all_clear_line(w)})" if w and w["possible"] else ""))

    # 2
    print("\n2. PER-POINT FLIPS  (verdict, severity or no_articles not the same in all runs)\n")
    moved = sum(len(f) for f in now["flips"].values())
    line = f"   {moved} of {now['points']} points moved; {now['points'] - moved} were the same in all {n} runs."
    if was:
        line += f"   (was {sum(len(f) for f in was['flips'].values())} of {was['points']})"
    print(line)
    for name in REPOS:
        for entry in now["flips"][name]:
            print(f"\n   {name} · {entry['finding_ref'][:60]}")
            for seen in entry["seen"]:
                empty = ", no_articles" if seen["no_articles"] else ""
                print(f"       {seen['times']}/{entry['runs']}  {seen['verdict']}/{seen['severity']}{empty}")
    print("\n   Counted apart, because a rescue hides it — which points the gate emptied:")
    for name in REPOS:
        for ref, times in sorted(now["emptied"][name].items(), key=lambda p: -p[1]):
            was_times = (was or {}).get("emptied", {}).get(name, {}).get(ref)
            print(f"       {name:<13} {times}/{n}   {ref[:56]:<58}" + (f" was {was_times}/{n}" if was else ""))

    # 3
    print("\n3. VERDICT ACCURACY against the signed key\n")
    print(f"   {'repo':<14} {'exact (verdict+severity)':<40} {'verdict only':<36} points")
    for name in REPOS:
        a, w = now["accuracy"][name], (was or {}).get("accuracy", {}).get(name)
        print(f"   {name:<14} {pair(band(a['exact']), band(w['exact']) if w else None, 24):<40} "
              f"{pair(band(a['verdict']), band(w['verdict']) if w else None, 20):<36} {a['points']}")
    print("\n   The two directions that must be zero in every run:")
    for direction, found in now["danger"].items():
        was_count = len((was or {}).get("danger", {}).get(direction, [])) if was else None
        print(f"       {direction.replace('_', ' ')}: {len(found)}"
              + (f"  — {', '.join(sorted(set(found)))}" if found else "   ✓")
              + (f"   (was {was_count})" if was else ""))

    # 4
    print("\n4. THE RELEVANCE GATE against the signed Agent 3 labels")
    print("   Test repos only, pooled per run. broken_shop is dev and is reported apart.\n")
    for where, title in (("test", "test repos (clean_shop + Flask-O-shop)"), ("dev", "broken_shop (dev, not comparable)")):
        rates, w = now["gate"][where], (was or {}).get("gate", {}).get(where)
        print(f"   {title}")
        for field, label, note in (("lenient_precision", "lenient precision  ", "target 70–80%"),
                                   ("strict_recall", "strict recall      ", "floor 70%"),
                                   ("strict_precision", "strict precision   ", "reported, not targeted"),
                                   ("wrong_drop_rate", "wrong-article drops", "what the target means")):
            print(f"       {label} {pair(band([r[field] for r in rates]), band([r[field] for r in w]) if w else None, 24):<50} {note}")
        kept = score.spread([r["kept"] for r in rates])
        print(f"       articles kept       {kept['mean']} of {rates[0]['delivered']} delivered"
              + (f"   was {score.spread([r['kept'] for r in w])['mean']}" if w else "") + "\n")

    # 5
    print("5. THE RE-SEARCH LOOP, pooled over every run\n")
    loop, w = now["loop"], (was or {}).get("loop")
    print(f"   points retried {loop['points_retried']} · rescued {loop['points_rescued']} · attempts {loop['attempts']}"
          f" · refused {len(loop['refused'])}"
          + (f"      was {w['points_retried']} · {w['points_rescued']} · {w['attempts']} · {len(w['refused'])}" if w else ""))
    m = loop["marks"]
    print(f"   articles added: {m['right']} right, {m['defensible']} defensible, {m['wrong']} wrong"
          + (f"      was {w['marks']['right']} right, {w['marks']['defensible']} defensible, {w['marks']['wrong']} wrong"
             if w else ""))
    seen: dict = {}
    for entry in loop["added"]:
        k = (entry["repo"], entry["finding_ref"], entry["display"], entry["mark"])
        seen[k] = seen.get(k, 0) + 1
    for (repo, ref, display, mark), times in sorted(seen.items(), key=lambda p: (-p[1], p[0])):
        print(f"       ×{times}  {mark.upper():<10} {display:<38} {repo} · {ref[:40]}")

    # 6
    print("\n6. THE KEY SAYS SATISFIED, A RUN SAYS UNCLEAR\n")
    any_found = False
    for name in REPOS:
        for entry in now["over_caution"][name]:
            any_found = True
            before = next((e for e in (was or {}).get("over_caution", {}).get(name, [])
                           if e["finding_ref"] == entry["finding_ref"]), None) if was else None
            print(f"   {name} · {entry['finding_ref'][:58]}   unclear in {entry['unclear_in']}/{entry['of']} runs"
                  + (f"   (was {before['unclear_in']}/{before['of']})" if before else ("   (was 0)" if was else "")))
            for reason in entry["reasons"][:3]:
                print(f"       reason: {reason[:104]}")
    if not any_found:
        print("   None." + (f"   (was {sum(len(v) for v in was['over_caution'].values())} points)" if was else ""))
    if was:
        gone = [(name, e["finding_ref"]) for name in REPOS for e in was["over_caution"][name]
                if e["finding_ref"] not in {x["finding_ref"] for x in now["over_caution"][name]}]
        for name, ref in gone:
            print(f"   {name} · {ref[:58]}   now never unclear   (was in every run)")
    print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score Agent 4 and Agent 5 over several runs.")
    parser.add_argument("--label", default="after", help="which measured system: a folder under evaluation/runs/")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS)
    parser.add_argument("--score", action="store_true", help="report from the runs already saved, calling nothing")
    parser.add_argument("--against", default=None, help="print another label's numbers beside these")
    parser.add_argument("--inputs", type=Path, default=None,
                        help="a folder of <repo>.agent3.json to start from, instead of the scored states")
    parser.add_argument("--rescore", action="store_true",
                        help="score the saved runs re-rated under today's severity rule; needs --score")
    args = parser.parse_args(argv)
    if args.rescore and not args.score:
        parser.error("--rescore re-rates the runs already saved, so it needs --score")

    if not args.score:
        print(f"Running {args.runs} times a repo under label {args.label!r}, from "
              f"{args.inputs or 'the scored states'}. Every run is saved before scoring.")
        for name in REPOS:
            make_runs(args.label, name, args.runs, args.inputs)
    report(metrics(args.label, args.runs, args.rescore),
           metrics(args.against, args.runs, args.rescore) if args.against else None)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
