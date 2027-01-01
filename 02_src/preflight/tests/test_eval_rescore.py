"""evaluation/harness/rescore.py: a saved run re-scored under today's severity rule, calling no model.

The current severity rule reads only the point's own facts, so a run judged before it can be
re-rated in Python. These tests read the saved runs themselves and never write to them.
"""

import copy
import json

import pytest

from harness import rescore
from judge import wording as w
from judge_helpers import EVALUATION

RUNS = EVALUATION / "runs"
GCS = "GCS_BUCKET=clean-shop-consent-receipts at .env.example:8"
FAVORITE = "POST /api/articles/<slug>/favorite at conduit/articles/views.py:88"


def run(*parts: str) -> dict:
    return json.loads(RUNS.joinpath(*parts).read_text(encoding="utf-8"))


def by_ref(state: dict) -> dict:
    return {finding["finding_ref"]: finding for finding in state["findings"]}


def test_a_low_the_old_rule_set_is_medium_and_nothing_else_moves():
    saved = run("fourth", "clean_shop", "1.json")

    after = rescore.rescore(saved)

    assert by_ref(saved)[GCS]["severity"] == w.LOW
    assert by_ref(after)[GCS]["severity"] == w.MEDIUM
    for was, now in zip(saved["findings"], after["findings"]):
        for key in ("finding_ref", "verdict", "articles", "resolve_by", "status", "summary", "unclear_because"):
            assert now[key] == was[key], (key, was["finding_ref"])
        if was["severity"] != w.LOW:
            assert now["severity"] == was["severity"], was["finding_ref"]
    assert after["verdict"] == saved["verdict"]


def test_the_rescue_that_lowered_a_point_is_undone():
    """flask-realworld's fourth run: a rescue found IR 33 and re-rated the favorite route low."""
    saved = run("realworld", "4.json")

    assert by_ref(saved)[FAVORITE]["severity"] == w.LOW
    assert by_ref(rescore.rescore(saved))[FAVORITE]["severity"] == w.MEDIUM


def test_the_saved_run_is_never_changed():
    saved = run("fourth", "clean_shop", "1.json")
    untouched = copy.deepcopy(saved)

    rescore.rescore(saved)
    rescore.moved(saved)

    assert saved == untouched


def test_a_finding_that_is_not_a_legal_point_keeps_its_severity():
    """The cross-border finding Agent 4 issues itself never came from rules.severity."""
    saved = run("fourth", "clean_shop", "1.json")
    points = {point["finding_ref"] for point in saved["legal_points"]}
    issued = [finding for finding in saved["findings"] if finding["finding_ref"] not in points]

    after = by_ref(rescore.rescore(saved))

    assert issued
    for finding in issued:
        assert after[finding["finding_ref"]]["severity"] == finding["severity"]


def test_moved_keeps_agent_5s_own_drift_apart_from_the_re_score():
    found = rescore.moved(run("fourth", "clean_shop", "1.json"))

    assert found["severities"] == {(w.LOW, w.MEDIUM): 1}
    assert found["verdict_saved"] == found["verdict_today"] == found["verdict_rescored"]


def test_main_reports_every_folder_and_writes_nothing(tmp_path, capsys):
    folder = tmp_path / "fourth" / "clean_shop"
    folder.mkdir(parents=True)
    (folder / "1.json").write_bytes((RUNS / "fourth" / "clean_shop" / "1.json").read_bytes())
    before = (folder / "1.json").read_bytes()

    assert rescore.main(tmp_path) == 0

    printed = capsys.readouterr().out
    assert "fourth/clean_shop" in printed and "low to medium ×1" in printed
    assert "launch verdicts moved by the re-score: 0" in printed
    assert (folder / "1.json").read_bytes() == before
    assert [path.name for path in folder.iterdir()] == ["1.json"]


def test_main_fails_when_the_re_score_itself_moves_a_launch_verdict(tmp_path, capsys):
    """A run whose saved severities understated its high points: re-rated, they are high again, and broken_shop's
    one violation says "Not ready to launch" where the saved severities said "Review before launch"."""
    saved = run("fourth", "broken_shop", "1.json")
    for finding in saved["findings"]:
        if finding["severity"] == w.HIGH:
            finding["severity"] = w.MEDIUM
    folder = tmp_path / "doctored"
    folder.mkdir()
    (folder / "1.json").write_text(json.dumps(saved), encoding="utf-8")

    assert rescore.main(tmp_path) == 1
    assert "MOVED BY THE RE-SCORE in run 1" in capsys.readouterr().out


def test_run_eval_re_scores_only_saved_runs_and_labels_its_report(capsys):
    from harness import run_eval

    with pytest.raises(SystemExit):
        run_eval.main(["--label", "fourth", "--rescore"])
    capsys.readouterr()

    runs = run_eval.saved("fourth", "clean_shop", 1, rescored=True)
    assert by_ref(runs[0])[GCS]["severity"] == w.MEDIUM
    assert run_eval.saved("fourth", "clean_shop", 1)[0] == run("fourth", "clean_shop", "1.json")

    run_eval.report(run_eval.metrics("fourth", 1, rescored=True))
    printed = capsys.readouterr().out
    assert printed.index("RE-SCORED, NOT MEASURED") < printed.index("1. LAUNCH-VERDICT STABILITY")
    assert "clean_shop point 7 is medium, not low" in printed
