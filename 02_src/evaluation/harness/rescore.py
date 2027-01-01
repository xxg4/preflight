"""Re-score saved runs under today's severity rule, calling no model. Hand-run; its functions are tested.

    preflight/.venv/Scripts/python.exe evaluation/harness/rescore.py      every saved run: what moved, and the verdicts

On 2026-09-23 the user adopted a severity rule that reads only the point's own facts (``judge/rules.py``). Severity is
then pure Python, so a run judged before the change can be re-rated without being judged again. A re-score keeps every
verdict, article and fact to confirm exactly as the run saved them, re-rates each finding with today's
``rules.severity``, and runs Agent 5 again, because its plan and its launch verdict read severity. No request is made.

**The saved runs are never overwritten.** They are the record of what each measured system did, and a re-score is
regenerated from them whenever it is asked for, like every report. ``run_eval.py --score --rescore`` and
``run_final.py --score --rescore`` score the re-scored runs; this prints what the re-score moved, run by run.

Agent 5 as it is today is what runs again, so a launch verdict could also differ from the saved one for a reason that
has nothing to do with severity: a change to Agent 5 made after the run. Each run is therefore advised twice, once on
its saved severities and once on the re-rated ones, and the two causes are reported apart.
"""

from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path

# This file lives in evaluation/harness/ (moved from preflight/eval/ on 2026-09-25). PROJECT is preflight/.
EVALUATION = Path(__file__).resolve().parent.parent
PROJECT = EVALUATION.parent / "preflight"
sys.path.insert(0, str(PROJECT))

from advise import agent as advisor                         # noqa: E402
from judge import rules                                     # noqa: E402

RUNS_DIR = EVALUATION / "runs"


def rerated(run: dict) -> dict:
    """A copy of one saved run with each finding's severity re-rated by today's rules.severity, and nothing else.

    A finding that is not one of the run's legal points -- the cross-border finding Agent 4 issues itself -- keeps its
    severity, because its severity never came from rules.severity.
    """
    state = copy.deepcopy(run)
    points = {point["finding_ref"]: point for point in state["legal_points"]}
    for finding in state["findings"]:
        point = points.get(finding["finding_ref"])
        if point is not None:
            finding["severity"] = rules.severity(point, state, finding["verdict"])
    return state


def advised(state: dict) -> dict:
    """Agent 5, as it is today, run again on a judged state: the saved plan and verdict are set aside first."""
    state = {key: value for key, value in state.items() if key not in advisor.ADVISOR_KEYS}
    return advisor.run_advisor(copy.deepcopy(state))


def rescore(run: dict) -> dict:
    """One saved run re-scored: its findings re-rated by today's severity rule, and Agent 5 run again on them."""
    return advised(rerated(run))


def moved(run: dict) -> dict:
    """What a re-score changes in one run, with Agent 5's own drift since the run kept apart from severity's effect."""
    after = rescore(run)
    unchanged = advised(run)
    changes = Counter((was["severity"], now["severity"]) for was, now in zip(run["findings"], after["findings"])
                      if was["severity"] != now["severity"])
    return {"severities": dict(changes),
            "verdict_saved": run["verdict"],
            "verdict_today": unchanged["verdict"],        # today's Agent 5 on the saved severities
            "verdict_rescored": after["verdict"]}         # today's Agent 5 on the re-rated severities


def folders(root: Path = RUNS_DIR) -> list[Path]:
    """Every folder of numbered runs under root, in a stable order."""
    return sorted({path.parent for path in root.rglob("*.json") if path.stem.isdigit()})


def main(root: Path = RUNS_DIR) -> int:
    """Print what the re-score moved in every saved run. Returns 1 if the severity rule itself moved a launch verdict."""
    moved_by_severity = 0
    print(f"{'runs':<24} {'n':>2}  {'severities re-rated':<34} launch verdicts")
    for folder in folders(root):
        runs = [json.loads(path.read_text(encoding="utf-8"))
                for path in sorted(folder.glob("*.json"), key=lambda path: int(path.stem)) if path.stem.isdigit()]
        found = [moved(run) for run in runs]
        severities = Counter()
        for one in found:
            severities.update(one["severities"])
        by_severity = [n for n, one in enumerate(found, start=1) if one["verdict_rescored"] != one["verdict_today"]]
        by_agent_5 = [n for n, one in enumerate(found, start=1) if one["verdict_today"] != one["verdict_saved"]]
        moved_by_severity += len(by_severity)
        shown = ", ".join(f"{was} to {now} ×{count}" for (was, now), count in sorted(severities.items())) or "none"
        if by_severity:
            verdicts = f"MOVED BY THE RE-SCORE in run {', '.join(map(str, by_severity))}"
        elif by_agent_5:
            verdicts = (f"unchanged by the re-score; today's Agent 5 differs from the saved run in run "
                        f"{', '.join(map(str, by_agent_5))}")
        else:
            verdicts = "unchanged"
        print(f"{folder.relative_to(root).as_posix():<24} {len(runs):>2}  {shown:<34} {verdicts}")
    print(f"\nlaunch verdicts moved by the re-score: {moved_by_severity}")
    return 1 if moved_by_severity else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
