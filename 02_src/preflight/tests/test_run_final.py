"""evaluation/harness/run_final.py: the harness for the unseen repos. It is hand-run and calls a model, so only its wiring is tested
here: which files each fixture names, the refusal of an unsigned key, and what its report prints. Nothing here runs
Agent 4; the report is read over the realworld runs already saved.
"""

import json

import pytest

from harness import run_final
from judge_helpers import EVALUATION, PROJECT


def realworld_runs() -> list[dict]:
    folder = EVALUATION / "runs" / "realworld"
    return [json.loads((folder / f"{n}.json").read_text(encoding="utf-8")) for n in range(1, 6)]


def test_every_fixture_names_a_committed_key_and_the_state_that_key_was_written_from():
    """A seen fixture is scored against the key written before anything was changed on it, from a state the fixed
    agents produced since, so its key names the first state, not this one."""
    for name, (key_path, state_path, runs_dir) in run_final.FIXTURES.items():
        key = json.loads(key_path.read_text(encoding="utf-8"))
        state = json.loads(state_path.read_text(encoding="utf-8"))

        if name in run_final.SEEN:
            assert (PROJECT.parent / key["state"]).resolve() != state_path.resolve(), name
            assert state["repo"]["commit_sha"] == key["commit"], name
            assert runs_dir == EVALUATION / "runs" / name
            continue
        assert (PROJECT.parent / key["state"]).resolve() == state_path.resolve(), name
        assert state["repo"]["commit_sha"] == key["commit"], name
        assert {point["finding_ref"] for point in state["legal_points"]} == \
            {point["finding_ref"] for point in key["points"] if point["from"] == "legal_points"}, name
        assert runs_dir == EVALUATION / "runs" / name


def test_an_unsigned_key_is_refused_before_a_single_run_is_made(tmp_path, monkeypatch):
    unsigned = tmp_path / "expected_verdicts_unseen.json"
    unsigned.write_text(json.dumps({"verified_by": [], "signed_off": None}), encoding="utf-8")
    for name in ("KEY", "STATE", "RUNS_DIR"):                   # main() rebinds them; put them back afterwards
        monkeypatch.setattr(run_final, name, getattr(run_final, name))
    monkeypatch.setitem(run_final.FIXTURES, "hospital", (unsigned, tmp_path / "state.json", tmp_path / "runs"))
    monkeypatch.setattr(run_final, "make_runs", lambda how_many: pytest.fail("a run was made against an unsigned key"))

    with pytest.raises(run_final.UnsignedKey):
        run_final.main(["--fixture", "hospital"])


def test_the_report_counts_the_false_all_clear_on_its_own(capsys):
    key = json.loads(run_final.FIXTURES["realworld"][0].read_text(encoding="utf-8"))
    runs = realworld_runs()

    run_final.report(dict(key, launch_verdict="Not ready to launch"), runs)

    printed = capsys.readouterr().out
    assert "1a. THE FALSE ALL-CLEAR" in printed
    assert "keyed 'Not ready to launch': 5/5  — run 1, 2, 3, 4, 5" in printed


def test_a_seen_fixtures_report_says_so_before_anything_else(capsys):
    key = json.loads(run_final.FIXTURES["realworld"][0].read_text(encoding="utf-8"))

    run_final.report(key, realworld_runs(), seen="SEEN NOW -- a post-hoc check.")

    printed = capsys.readouterr().out
    assert printed.index("POST-HOC CHECK ON A SEEN REPO") < printed.index("SEEN NOW -- a post-hoc check.") \
        < printed.index("1. LAUNCH-VERDICT STABILITY")
    assert "THE FINAL TEST" not in printed


def test_a_repo_keyed_all_clear_is_reported_as_no_evidence_never_as_a_pass(capsys):
    key = json.loads(run_final.FIXTURES["realworld"][0].read_text(encoding="utf-8"))

    run_final.report(key, realworld_runs())

    printed = capsys.readouterr().out
    line = next(line for line in printed.split("\n") if line.startswith("   keyed 'No major issues found': cannot"))
    assert "✓" not in line and "0/5" not in line


def test_a_re_score_needs_the_saved_runs(monkeypatch):
    for name in ("KEY", "STATE", "RUNS_DIR"):
        monkeypatch.setattr(run_final, name, getattr(run_final, name))
    monkeypatch.setattr(run_final, "make_runs", lambda how_many: pytest.fail("a run was made for a re-score"))

    with pytest.raises(SystemExit):
        run_final.main(["--rescore"])


def test_a_re_score_is_read_from_the_saved_runs_and_says_so_before_any_number(monkeypatch, capsys):
    """The current severity rule re-rates saved runs in Python; the report must not pass that off as a
    measurement, least of all on the unseen repos."""
    monkeypatch.setattr(run_final, "RUNS_DIR", run_final.FIXTURES["realworld"][2])
    key = json.loads(run_final.FIXTURES["realworld"][0].read_text(encoding="utf-8"))

    runs = run_final.saved(5, rescored=True)
    run_final.report(key, runs, rescored=True)

    favorite = "POST /api/articles/<slug>/favorite at conduit/articles/views.py:88"
    assert {f["severity"] for run in runs for f in run["findings"] if f["finding_ref"] == favorite} == {"medium"}
    printed = capsys.readouterr().out
    assert printed.index("RE-SCORED, NOT MEASURED") < printed.index("1. LAUNCH-VERDICT STABILITY")
    assert "not evidence of better detection on unseen code" in printed


def test_every_unseen_keys_prose_and_json_copies_agree():
    """The prose key is the record the user signs, and the JSON is what the scorer reads: they must say the same."""
    for key_path in {key_path for key_path, _, _ in run_final.FIXTURES.values()}:
        key = json.loads(key_path.read_text(encoding="utf-8"))
        prose = (key_path.parent / (key_path.stem.upper() + ".md")).read_text(encoding="utf-8")
        counts = key["counts"]

        assert f"| launch verdict | **{key['launch_verdict']}** |" in prose, key_path.name
        assert f"{counts['violated']} / {counts['unclear']} / {counts['satisfied']}" in prose, key_path.name
        assert f"{counts['high']} / {counts['medium']} / {counts['low']} / {counts['none']}" in prose, key_path.name
        assert len(key["points"]) == counts["violated"] + counts["unclear"] + counts["satisfied"], key_path.name


def test_the_hospital_management_key_was_written_before_agent_4_and_signed():
    """Written before Agent 4 ran on the repo and signed before any run was made; the harness refuses any unsigned
    key."""
    key = json.loads(run_final.FIXTURES["hospital_management"][0].read_text(encoding="utf-8"))

    assert key["written_before_agent4_ran"]
    assert (key["verified_by"], key["signed_off"]) == (["Mohannad"], "2026-09-23")
