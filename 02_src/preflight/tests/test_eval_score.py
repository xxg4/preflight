"""evaluation/harness/score.py: the scorer itself, on states written by hand.

A scorer with a bug reports wrong numbers confidently, and the evaluation's whole output is numbers, so the arithmetic is
checked against cases small enough to count by eye. Nothing here runs Agent 4: these are states shaped like the
ones it writes.
"""

import pytest

from harness import score

RIGHT, DEFENSIBLE, WRONG = score.RIGHT, score.DEFENSIBLE, score.WRONG


def finding(ref: str, verdict: str = "unclear", severity: str = "medium", status: str = "judged",
            kept: list[tuple] = (), dropped: list[tuple] = (), searched: int = 0,
            because: list[str] = ()) -> dict:
    """A finding, with kept and dropped articles given as (match_id, doc, article, paragraph)."""
    return {
        "finding_ref": ref, "verdict": verdict, "severity": severity, "status": status,
        "searched_again": searched, "summary": "", "basis": "model", "rule": None,
        "articles": [{"match_id": mid, "citation": {"doc": d, "article": a, "paragraph": p},
                      "display": f"{d} {a}", "why": "", "text": ""} for mid, d, a, p in kept],
        "articles_dropped": [{"match_id": mid, "display": f"{d} {a}", "why": "no"}
                             for mid, d, a, p in dropped],
        "evidence": [], "unclear_because": list(because), "resolve_by": None,
    }


def state(findings: list[dict], matches: list[tuple] = (), points: list[tuple] = (),
          verdict: str = "Review before launch", searches: dict | None = None,
          judge_searches: list[dict] = ()) -> dict:
    """A state, with matches given as (finding_ref, match_id, doc, article, paragraph)."""
    return {
        "legal_points": [{"finding_ref": ref, "query_builder": builder} for ref, builder in points],
        "legal_matches": [{"finding_ref": ref, "id": mid, "rank": 1,
                           "citation": {"doc": d, "article": a, "paragraph": p}, "display": f"{d} {a}"}
                          for ref, mid, d, a, p in matches],
        "findings": findings,
        "judge_status": {"searches": searches or {"points_retried": 0, "points_rescued": 0, "attempts": 0}},
        "judge_searches": list(judge_searches),
        "verdict": verdict,
    }


# ---------------------------------------------------------------------------
# Reading the labels
# ---------------------------------------------------------------------------

def test_a_label_on_a_paragraph_marks_that_paragraph():
    marks = {("LAW", 13, 1): RIGHT}

    assert score.mark_of(marks, {"doc": "LAW", "article": 13, "paragraph": 1}) == RIGHT
    assert score.mark_of(marks, {"doc": "LAW", "article": 13, "paragraph": 2}) == WRONG


def test_a_label_on_a_whole_article_marks_every_paragraph_of_it():
    """The labels were written at whichever grain the duty sits at, and Agent 3's own scorer reads them this way."""
    marks = {("LAW", 13, None): RIGHT}

    assert score.mark_of(marks, {"doc": "LAW", "article": 13, "paragraph": 4}) == RIGHT
    assert score.mark_of(marks, {"doc": "LAW", "article": 13, "paragraph": None}) == RIGHT
    assert score.mark_of(marks, {"doc": "IR", "article": 13, "paragraph": 4}) == WRONG


def test_an_article_no_label_names_is_wrong():
    assert score.mark_of({}, {"doc": "LAW", "article": 27, "paragraph": 3}) == WRONG


def test_the_real_signed_labels_load():
    """A guard on the label files themselves: a renamed key here would silently mark everything wrong."""
    for name in ("broken_shop", "clean_shop", "flask_o_shop"):
        marks = score.labels_for(name)
        assert marks and any(by_citation for by_citation in marks.values())


def test_a_curated_point_is_found_by_its_builder():
    """Nothing ranked a curated point and nothing labelled it, so it is never scored for retrieval quality."""
    given = state([], points=[("a", "openai"), ("basis", "curated")])

    assert score.curated_points(given) == {"basis"}


# ---------------------------------------------------------------------------
# 1. Launch-verdict stability
# ---------------------------------------------------------------------------

def test_stability_counts_the_runs_that_gave_the_keyed_verdict():
    runs = [state([], verdict="Review before launch"), state([], verdict="Review before launch"),
            state([], verdict="Not ready to launch")]

    found = score.verdict_stability(runs, "Review before launch")

    assert found["matched"] == 2 and found["of"] == 3
    assert found["seen"] == {"Not ready to launch": 1, "Review before launch": 2}


# ---------------------------------------------------------------------------
# 1a. The false all-clear, the dangerous direction at the launch verdict
# ---------------------------------------------------------------------------

def test_an_all_clear_where_the_key_says_not_ready_is_a_false_all_clear():
    runs = [state([], verdict="No major issues found"), state([], verdict="Not ready to launch"),
            state([], verdict="No major issues found")]

    found = score.false_all_clear(runs, "Not ready to launch")

    assert found == {"keyed": "Not ready to launch", "possible": True, "runs": [1, 3], "of": 3}


def test_an_all_clear_where_the_key_says_review_is_a_false_all_clear_too():
    runs = [state([], verdict="No major issues found")]

    assert score.false_all_clear(runs, "Review before launch")["runs"] == [1]


def test_a_verdict_that_is_not_the_all_clear_is_not_counted_even_when_it_is_softer_than_the_key():
    """Review where the key says Not ready is a mismatch stability counts, but it still sends the founder to look."""
    runs = [state([], verdict="Review before launch"), state([], verdict="Not ready to launch")]

    assert score.false_all_clear(runs, "Not ready to launch")["runs"] == []


def test_where_the_key_says_all_clear_it_cannot_occur_and_is_not_reported_as_a_pass():
    runs = [state([], verdict="No major issues found")]

    found = score.false_all_clear(runs, "No major issues found")

    assert found["possible"] is False and found["runs"] == [] and found["of"] == 1


def test_the_per_point_directions_cannot_see_a_false_all_clear():
    """Why it is counted on its own: the breach came back unclear, which neither per-point direction counts, and the
    report still told the founder they were fine."""
    keyed = {"basis": {"verdict": "violated", "severity": "high"}, "field": {"verdict": "unclear", "severity": "medium"}}
    run = state([finding("basis", "unclear", "medium"), finding("field", "unclear", "medium")],
                verdict="No major issues found")

    per_point = score.accuracy(run, keyed)

    assert per_point["satisfied_where_key_says_violated"] == [] == per_point["violated_where_key_says_satisfied"]
    assert per_point["exact"] == 1                              # half the points exactly right...
    assert score.false_all_clear([run], "Not ready to launch")["runs"] == [1]   # ...and a false all-clear


def test_the_all_clear_is_agent_5s_own_words():
    from advise import wording

    assert score.ALL_CLEAR == wording.NO_MAJOR_ISSUES
    assert set(score.NOT_ALL_CLEAR) == {wording.NOT_READY, wording.REVIEW} == set(wording.VERDICTS) - {score.ALL_CLEAR}


# ---------------------------------------------------------------------------
# 2. Flips
# ---------------------------------------------------------------------------

def test_a_point_that_never_moved_is_not_a_flip():
    runs = [state([finding("a")]), state([finding("a")])]

    assert score.flips(runs) == []


def test_a_point_whose_verdict_moved_is_a_flip_with_its_counts():
    runs = [state([finding("a", verdict="satisfied", severity="none")]),
            state([finding("a")]), state([finding("a")])]

    moved = score.flips(runs)

    assert len(moved) == 1 and moved[0]["finding_ref"] == "a"
    assert moved[0]["seen"][0] == {"verdict": "unclear", "severity": "medium", "no_articles": False, "times": 2}
    assert moved[0]["seen"][1]["times"] == 1


def test_a_severity_that_moved_is_a_flip_even_with_the_same_verdict():
    runs = [state([finding("a", severity="high")]), state([finding("a", severity="medium")])]

    assert len(score.flips(runs)) == 1


def test_an_emptied_gate_that_moved_is_a_flip_even_with_the_same_verdict_and_severity():
    """Which points the gate empties is what moved most between the two live runs, so it is counted."""
    runs = [state([finding("a", status="no_articles")]), state([finding("a", status="judged")])]

    assert len(score.flips(runs)) == 1


def test_a_point_missing_from_a_run_is_a_flip():
    runs = [state([finding("a")]), state([])]

    assert [entry["finding_ref"] for entry in score.flips(runs)] == ["a"]


# ---------------------------------------------------------------------------
# 3. Accuracy
# ---------------------------------------------------------------------------

def test_accuracy_counts_exact_verdict_and_severity_matches_apart():
    keyed = {"a": {"verdict": "unclear", "severity": "high"}, "b": {"verdict": "satisfied", "severity": "none"}}
    run = state([finding("a", "unclear", "medium"), finding("b", "satisfied", "none")])

    found = score.accuracy(run, keyed)

    assert found == {"points": 2, "exact": 1, "verdict": 2, "severity": 1,
                     "satisfied_where_key_says_violated": [], "violated_where_key_says_satisfied": []}


def test_saying_a_duty_is_met_where_the_key_says_violated_is_counted_apart():
    keyed = {"a": {"verdict": "violated", "severity": "high"}}
    run = state([finding("a", "satisfied", "none")])

    assert score.accuracy(run, keyed)["satisfied_where_key_says_violated"] == ["a"]


def test_accusing_a_founder_the_key_says_complies_is_counted_apart():
    """EXPECTED.md calls this the failure that hurts founders most."""
    keyed = {"a": {"verdict": "satisfied", "severity": "none"}}
    run = state([finding("a", "violated", "high")])

    assert score.accuracy(run, keyed)["violated_where_key_says_satisfied"] == ["a"]


def test_an_unclear_in_either_direction_is_neither_dangerous_direction():
    keyed = {"a": {"verdict": "violated", "severity": "high"}, "b": {"verdict": "satisfied", "severity": "none"}}
    run = state([finding("a", "unclear", "high"), finding("b", "unclear", "medium")])

    found = score.accuracy(run, keyed)

    assert found["satisfied_where_key_says_violated"] == []
    assert found["violated_where_key_says_satisfied"] == []


# ---------------------------------------------------------------------------
# 4. The gate
# ---------------------------------------------------------------------------

@pytest.fixture
def gated():
    """One point, four delivered articles: two kept (one right, one wrong) and two dropped (one right, one wrong)."""
    matches = [("a", "m1", "LAW", 13, 1), ("a", "m2", "LAW", 27, 3),
               ("a", "m3", "IR", 4, 1), ("a", "m4", "IR", 30, None)]
    run = state([finding("a", kept=[("m1", "LAW", 13, 1), ("m2", "LAW", 27, 3)],
                         dropped=[("m3", "IR", 4, 1), ("m4", "IR", 30, None)])],
                matches=matches, points=[("a", "openai")])
    labels = {"a": {("LAW", 13, 1): RIGHT, ("IR", 4, 1): RIGHT, ("LAW", 27, None): DEFENSIBLE}}
    return run, labels


def test_the_gate_counts_what_was_delivered_kept_and_dropped_by_mark(gated):
    run, labels = gated

    counts = score.gate(run, labels, skip=set())

    assert counts["delivered"] == {RIGHT: 2, DEFENSIBLE: 1, WRONG: 1}
    assert counts["kept"] == {RIGHT: 1, DEFENSIBLE: 1, WRONG: 0}
    assert counts["dropped"] == {RIGHT: 1, DEFENSIBLE: 0, WRONG: 1}


def test_the_four_rates_are_what_the_target_is_set_on(gated):
    run, labels = gated

    rates = score.gate_rates(score.gate(run, labels, skip=set()))

    assert rates["lenient_precision"] == 100.0          # both kept articles apply
    assert rates["strict_precision"] == 50.0            # one of the two is the duty the point turns on
    assert rates["strict_recall"] == 50.0              # one of the two right articles was kept
    assert rates["wrong_drop_rate"] == 100.0           # the one wrong article was dropped
    assert rates["kept"] == 2 and rates["delivered"] == 4


def test_a_curated_point_is_not_scored(gated):
    run, labels = gated

    assert score.gate(run, labels, skip={"a"}) == \
        {place: {RIGHT: 0, DEFENSIBLE: 0, WRONG: 0} for place in ("delivered", "kept", "dropped")}


def test_an_article_a_rescue_added_is_not_counted_as_the_gate_keeping_one():
    """It was never part of what the gate was asked to judge."""
    run = state([finding("a", kept=[("rescued-1", "LAW", 19, None)], searched=1)],
                matches=[("a", "m1", "LAW", 13, 1)], points=[("a", "openai")])

    counts = score.gate(run, {"a": {("LAW", 19, None): RIGHT, ("LAW", 13, 1): RIGHT}}, skip=set())

    assert counts["kept"] == {RIGHT: 0, DEFENSIBLE: 0, WRONG: 0}
    assert counts["delivered"] == {RIGHT: 1, DEFENSIBLE: 0, WRONG: 0}


def test_an_article_looked_up_by_a_rule_is_not_counted_either():
    """Nothing ranked it, so it says nothing about the gate."""
    run = state([{**finding("a"), "articles": [{"match_id": None, "display": "LAW 29",
                                                "citation": {"doc": "LAW", "article": 29, "paragraph": None},
                                                "why": "", "text": ""}]}],
                matches=[("a", "m1", "LAW", 13, 1)], points=[("a", "openai")])

    assert score.gate(run, {}, skip=set())["kept"] == {RIGHT: 0, DEFENSIBLE: 0, WRONG: 0}


def test_a_rate_with_no_denominator_is_none_rather_than_zero():
    """A repo that was delivered no wrong article has no drop rate, which is not the same as dropping none."""
    rates = score.gate_rates({"delivered": {RIGHT: 1, DEFENSIBLE: 0, WRONG: 0},
                              "kept": {RIGHT: 1, DEFENSIBLE: 0, WRONG: 0},
                              "dropped": {RIGHT: 0, DEFENSIBLE: 0, WRONG: 0}})

    assert rates["wrong_drop_rate"] is None
    assert rates["strict_recall"] == 100.0


# ---------------------------------------------------------------------------
# 5. The loop
# ---------------------------------------------------------------------------

def test_the_loop_reports_what_it_cost_and_marks_what_it_added():
    run = state([finding("a", kept=[("r1", "LAW", 19, None), ("r2", "LAW", 2, 1)], searched=1)],
                searches={"points_retried": 1, "points_rescued": 1, "attempts": 2},
                judge_searches=[{"finding_ref": "a", "refused": ""},
                                {"finding_ref": "b", "refused": "refused: the index is wrong"}])

    found = score.rescues([run], {"a": {("LAW", 19, None): RIGHT}})

    assert (found["points_retried"], found["points_rescued"], found["attempts"]) == (1, 1, 2)
    assert found["marks"] == {RIGHT: 1, DEFENSIBLE: 0, WRONG: 1}
    assert found["refused"] == ["refused: the index is wrong"]


def test_a_point_that_was_searched_and_rescued_nothing_adds_nothing():
    run = state([finding("a", searched=2, status="no_articles")])

    assert score.rescues([run], {})["added"] == []


# ---------------------------------------------------------------------------
# 6. Over-caution
# ---------------------------------------------------------------------------

def test_a_point_the_key_calls_satisfied_that_came_back_unclear_is_counted_with_its_reason():
    keyed = {"a": {"verdict": "satisfied", "severity": "none"}}
    runs = [state([finding("a", "unclear", "medium", because=["no record was found"])]),
            state([finding("a", "satisfied", "none")])]

    found = score.over_caution(runs, keyed)

    assert found == [{"finding_ref": "a", "unclear_in": 1, "of": 2, "reasons": ["no record was found"]}]


def test_a_point_the_key_calls_unclear_is_not_over_caution():
    keyed = {"a": {"verdict": "unclear", "severity": "medium"}}

    assert score.over_caution([state([finding("a", "unclear")])], keyed) == []


# ---------------------------------------------------------------------------
# Spreads
# ---------------------------------------------------------------------------

def test_a_spread_is_the_mean_and_the_range():
    assert score.spread([10, 20, 30]) == {"mean": 20.0, "low": 10, "high": 30, "n": 3}


def test_a_spread_ignores_the_nones_a_zero_denominator_gives():
    assert score.spread([None, 50, None]) == {"mean": 50.0, "low": 50, "high": 50, "n": 1}
    assert score.spread([None])["mean"] is None


# ---------------------------------------------------------------------------
# What a report prints for the false all-clear
# ---------------------------------------------------------------------------

def test_a_false_all_clear_is_printed_with_the_runs_that_gave_it():
    assert score.false_all_clear_line({"keyed": "Not ready to launch", "possible": True, "runs": [2, 5], "of": 5}) \
        == "2/5  — run 2, 5"


def test_none_is_printed_as_a_pass_only_where_one_could_have_occurred():
    passed = score.false_all_clear_line({"keyed": "Review before launch", "possible": True, "runs": [], "of": 5})
    keyed_clean = score.false_all_clear_line({"keyed": "No major issues found", "possible": False, "runs": [], "of": 5})

    assert passed == "0/5   ✓"
    assert keyed_clean.startswith("cannot occur here") and "✓" not in keyed_clean and "0/" not in keyed_clean
