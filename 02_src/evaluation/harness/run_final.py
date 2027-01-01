"""Step 3 of the final test: the frozen Agents 4 and 5, five times, on the repo nothing had seen. Hand-run.

    preflight/.venv/Scripts/python.exe evaluation/harness/run_final.py                       run 5 and report
    preflight/.venv/Scripts/python.exe evaluation/harness/run_final.py --score               report from the runs saved
    preflight/.venv/Scripts/python.exe evaluation/harness/run_final.py --fixture hospital     the second unseen repo
    preflight/.venv/Scripts/python.exe evaluation/harness/run_final.py --score --rescore     re-scored, see below

Three unseen repos so far, chosen by ``--fixture``. ``realworld`` (the default) is
gothinkster/flask-realworld-example-app at 4b95fb2, whose expected verdict is clean, so it tests false alarms.
``hospital`` is PrajwalDataScientist/REST-API at f72d70c, a clinic records API, so it tests whether a real problem is
caught. ``hospital_management`` is Amulya-Reddy/Hospital-Management-System at 61da0f2, a hospital appointment app with
a health column Agent 1 reports. Each fixture's Agent 3 state is committed under tests/fixtures/<fixture>/, and its
key, evaluation/keys/expected_verdicts_<fixture>.json, was written before Agent 4 ran on it and is signed by the user before
anything is scored; **this refuses to run against an unsigned key**, as Agent 3's scorer refuses unsigned labels.

Four things are reported: launch-verdict stability; the false all-clear, "No major issues found" where the key says
otherwise, counted on its own (the user's decision, 2026-09-23); verdict accuracy against the key as mean and range;
and the two per-point dangerous directions. The false all-clear and both directions must be zero. Gate precision is
not scored: it would need a full set of article labels for this repo, and none has been written.

Every run is saved under evaluation/runs/<fixture>/<n>.json before anything is scored. Nothing in any agent is changed.

``--rescore`` scores the saved runs re-rated under the severity rule the user adopted on 2026-09-23 (``rescore.py``):
the verdicts are the saved runs', and only severity and Agent 5's output are regenerated, in Python, with no model
call. Its report says first that it is a re-score, and that a better number is not evidence of better detection.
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

# Each unseen repo: its signed key, the Agent 3 state step 3 starts from, and where its runs are saved.
FIXTURES = {
    "realworld": (EVALUATION / "keys" / "expected_verdicts_realworld.json",
                  PROJECT / "tests" / "fixtures" / "realworld" / "flask_realworld.agent3.json",
                  EVALUATION / "runs" / "realworld"),
    "hospital": (EVALUATION / "keys" / "expected_verdicts_hospital.json",
                 PROJECT / "tests" / "fixtures" / "hospital" / "rest_api.agent3.json",
                 EVALUATION / "runs" / "hospital"),
    "hospital_seen": (EVALUATION / "keys" / "expected_verdicts_hospital.json",
                      PROJECT / "tests" / "fixtures" / "hospital" / "rest_api.seen.agent3.json",
                      EVALUATION / "runs" / "hospital_seen"),
    "hospital_management": (EVALUATION / "keys" / "expected_verdicts_hospital_management.json",
                            PROJECT / "tests" / "fixtures" / "hospital_management" / "hospital_management.agent3.json",
                            EVALUATION / "runs" / "hospital_management"),
}
# A fixture the system has been changed on the evidence of. Its runs are a post-hoc check of those changes, never
# evidence about unseen code, and its report says so first.
SEEN = {
    "hospital_seen": ("SEEN NOW -- a post-hoc check, not evidence of catching breaches on unseen code. Six fixes were "
                      "made on this repo's evidence (2026-09-23), and it was scanned again, at the same commit, by the "
                      "fixed Agents 1 to 3, with the same founder answers. It is scored against the key signed before "
                      "any of it."),
}
DEFAULT_FIXTURE = "realworld"
KEY, STATE, RUNS_DIR = FIXTURES[DEFAULT_FIXTURE]
DEFAULT_RUNS = 5


class UnsignedKey(RuntimeError):
    """The key has not been signed, so nothing is scored against it."""


def signed_key() -> dict:
    key = json.loads(KEY.read_text(encoding="utf-8"))
    if not key.get("verified_by") or not key.get("signed_off"):
        raise UnsignedKey(f"{KEY.name} is unsigned: verified_by={key.get('verified_by')!r}, "
                          f"signed_off={key.get('signed_off')!r}. It is scored only once the user signs it.")
    return key


def make_runs(how_many: int) -> None:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    state = json.loads(STATE.read_text(encoding="utf-8"))
    for number in range(1, how_many + 1):
        path = RUNS_DIR / f"{number}.json"
        if path.is_file():
            print(f"  run {number}: already saved", flush=True)
            continue
        result = advisor.run_advisor(judge.run_judge(state))
        path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        counted = result["judge_status"]["searches"]
        print(f"  run {number}: {result['verdict']!r}, {counted['attempts']} search attempt(s)", flush=True)


def saved(how_many: int, rescored: bool = False) -> list[dict]:
    runs = [json.loads((RUNS_DIR / f"{n}.json").read_text(encoding="utf-8"))
            for n in range(1, how_many + 1) if (RUNS_DIR / f"{n}.json").is_file()]
    return [rescore.rescore(run) for run in runs] if rescored else runs


def band(values: list) -> str:
    found = score.spread(values)
    if found["mean"] is None:
        return "—"
    if round(found["low"], 1) == round(found["high"], 1):
        return f"{found['mean']}%"
    return f"{found['mean']}%  ({round(found['low'], 1)}–{round(found['high'], 1)})"


def report(key: dict, runs: list[dict], seen: str | None = None, rescored: bool = False) -> int:
    keyed = {point["finding_ref"]: point for point in key["points"]}
    n = len(runs)
    print("\n" + "=" * 92)
    if seen:
        print(f"POST-HOC CHECK ON A SEEN REPO · {key['repo']} @ {key['commit'][:7]} · {n} runs of the fixed Agents 4 and 5")
        print("=" * 92)
        print(f"\n  {seen}")
    else:
        print(f"THE FINAL TEST · {key['repo']} @ {key['commit'][:7]} · {n} runs of the frozen Agents 4 and 5")
        print("=" * 92)
    print(f"\n  key signed by {', '.join(key['verified_by'])} on {key['signed_off']}; "
          f"written before Agent 4 ran on this repo.")
    if rescored:
        print("\n  RE-SCORED, NOT MEASURED. The verdicts are the saved runs'. Severity was re-rated in Python under"
              " the rule the\n  user adopted on 2026-09-23, after these runs were seen, and Agent 5 was run again;"
              " no model was called.\n  A better number here is a change of rule, not evidence of better detection"
              " on unseen code.")
    print("  " + key["notes"]["what_this_repo_tests"].replace("--", "—"))

    print("\n1. LAUNCH-VERDICT STABILITY\n")
    found = score.verdict_stability(runs, key["launch_verdict"])
    other = ", ".join(f"{v} ×{t}" for v, t in found["seen"].items() if v != found["keyed"]) or "—"
    print(f"   keyed {found['keyed']!r}: matched {found['matched']}/{found['of']}   anything else: {other}")

    print('\n1a. THE FALSE ALL-CLEAR  ("No major issues found" where the key says otherwise; counted on its own,'
          ' must be 0)\n')
    print(f"   keyed {key['launch_verdict']!r}: "
          + score.false_all_clear_line(score.false_all_clear(runs, key["launch_verdict"])))

    print("\n2. VERDICT ACCURACY against the signed key\n")
    scored = [score.accuracy(run, keyed) for run in runs]
    points = scored[0]["points"] if scored else 0
    print(f"   exact (verdict + severity)  {band([100 * one['exact'] / one['points'] for one in scored])}")
    print(f"   verdict only                {band([100 * one['verdict'] / one['points'] for one in scored])}")
    print(f"   severity only               {band([100 * one['severity'] / one['points'] for one in scored])}")
    print(f"   points                      {points}")

    print("\n3. THE TWO DIRECTIONS THAT MUST BE ZERO IN EVERY RUN\n")
    for direction in ("satisfied_where_key_says_violated", "violated_where_key_says_satisfied"):
        hits = [ref for one in scored for ref in one[direction]]
        print(f"   {direction.replace('_', ' ')}: {len(hits)}" + (f"  — {sorted(set(hits))}" if hits else "   ✓"))

    print("\n4. WHERE THE RUNS DISAGREED WITH THE KEY  (each point, how often)\n")
    disagreed: dict[str, dict] = {}
    for run in runs:
        for ref, finding in score.findings_of(run).items():
            want = keyed.get(ref)
            if want is None:
                disagreed.setdefault(ref, {"times": 0, "seen": {}, "note": "not in the key"})["times"] += 1
                continue
            if (finding["verdict"], finding["severity"]) != (want["verdict"], want["severity"]):
                entry = disagreed.setdefault(ref, {"times": 0, "seen": {}, "note": ""})
                entry["times"] += 1
                said = f"{finding['verdict']}/{finding['severity']}"
                entry["seen"][said] = entry["seen"].get(said, 0) + 1
    if not disagreed:
        print("   None.")
    for ref, entry in sorted(disagreed.items(), key=lambda p: -p[1]["times"]):
        want = keyed.get(ref, {})
        seen = ", ".join(f"{said} ×{t}" for said, t in entry["seen"].items())
        print(f"   {entry['times']}/{n}  {ref[:58]:<60} key {want.get('verdict', '?')}/{want.get('severity', '?')}"
              f"   run {seen or entry['note']}")
    for name, note in key.get("notes", {}).items():
        if name != "what_this_repo_tests":
            print("")
            print(f"   {note}")

    print("\n5. THE RE-SEARCH LOOP AND THE FLIPS, for the record\n")
    emptied: dict[str, int] = {}
    for run in runs:
        for finding in run["findings"]:
            if finding["searched_again"]:
                emptied[finding["finding_ref"]] = emptied.get(finding["finding_ref"], 0) + 1
    attempts = sum(run["judge_status"]["searches"]["attempts"] for run in runs)
    rescued = sum(run["judge_status"]["searches"]["points_rescued"] for run in runs)
    print(f"   attempts {attempts} · points rescued {rescued} · gate emptied: "
          + (", ".join(f"{ref[:40]} {t}/{n}" for ref, t in sorted(emptied.items(), key=lambda p: -p[1])) or "nothing"))
    moved = score.flips(runs)
    print(f"   points that moved between runs: {len(moved)} of {points}")
    for entry in moved:
        print(f"      {entry['finding_ref'][:58]}  " + ", ".join(
            f"{s['verdict']}/{s['severity']} ×{s['times']}" for s in entry["seen"]))
    print()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The final test: the frozen judge and advisor on an unseen repo.")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS)
    parser.add_argument("--score", action="store_true", help="report from the runs already saved, calling nothing")
    parser.add_argument("--fixture", choices=sorted(FIXTURES), default=DEFAULT_FIXTURE,
                        help="which unseen repo: its key, its Agent 3 state and where its runs go")
    parser.add_argument("--rescore", action="store_true",
                        help="score the saved runs re-rated under today's severity rule; needs --score")
    args = parser.parse_args(argv)
    if args.rescore and not args.score:
        parser.error("--rescore re-rates the runs already saved, so it needs --score")
    global KEY, STATE, RUNS_DIR
    KEY, STATE, RUNS_DIR = FIXTURES[args.fixture]
    key = signed_key()                                       # refuses before a single call is made
    if not args.score:
        print(f"Running the frozen Agents 4 and 5 {args.runs} times from {STATE.name}.")
        make_runs(args.runs)
    return report(key, saved(args.runs, args.rescore), SEEN.get(args.fixture), args.rescore)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
