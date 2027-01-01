"""Four wording changes are presentation only, and this is the proof.

Agents 4 and 5 are frozen. On every saved final state -- the three fixture repos and the unseen repo -- re-running
the parts the fixes touched must leave every verdict, severity, article and action grouping exactly as it was, with
only the sentences a founder reads changed. The saved states were written by the code before the fixes, so they
are the "before"; what this file recomputes is the "after".

One action may be new, and only one kind of it: Agent 5 lists a binary file the scan skipped under
things to confirm. It comes from scan_status rather than from a finding, so it
closes no finding; every action made from findings must still be exactly as it was.
"""

import copy
import json

import pytest

from advise import agent as advisor
from advise import wording as aw
from judge import rules
from judge import wording as jw
from judge_helpers import EVALUATION

SAVED = {
    "broken_shop": EVALUATION / "runs" / "third" / "broken_shop" / "1.json",
    "clean_shop": EVALUATION / "runs" / "third" / "clean_shop" / "1.json",
    "flask_o_shop": EVALUATION / "runs" / "third" / "flask_o_shop" / "1.json",
    "flask_realworld": EVALUATION / "runs" / "realworld" / "1.json",
}


@pytest.fixture(params=SAVED, ids=list(SAVED))
def before(request) -> dict:
    return json.loads(SAVED[request.param].read_text(encoding="utf-8"))


def rerun(before: dict) -> dict:
    """Agent 4's Python re-applied to its own saved findings, then Agent 5 run again on them."""
    after = copy.deepcopy(before)
    points = {point["finding_ref"]: point for point in after["legal_points"]}
    for finding in after["findings"]:
        if finding["verdict"] == jw.UNCLEAR and finding["finding_ref"] in points:
            finding["resolve_by"] = rules.resolve_by(points[finding["finding_ref"]], after, finding["articles"])
    for key in advisor.ADVISOR_KEYS:
        after.pop(key)
    return advisor.run_advisor(after)


GROUPING = ("kind", "severity", "effort", "finding_refs", "articles", "where")


def test_every_verdict_severity_and_article_is_unchanged(before):
    after = rerun(before)

    for was, now in zip(before["findings"], after["findings"]):
        assert (now["verdict"], now["severity"]) == (was["verdict"], was["severity"]), was["finding_ref"]
        assert now["articles"] == was["articles"], was["finding_ref"]
        assert now["status"] == was["status"]


def test_every_resolve_by_kind_is_unchanged(before):
    """The fixes changed the sentence for a kind, never which kind a point gets."""
    after = rerun(before)

    for was, now in zip(before["findings"], after["findings"]):
        was_kind = (was["resolve_by"] or {}).get("kind")
        now_kind = (now["resolve_by"] or {}).get("kind")
        assert now_kind == was_kind, was["finding_ref"]


def test_the_action_grouping_and_order_are_unchanged(before):
    after = rerun(before)

    from_findings = [action for action in after["action_plan"] if action["finding_refs"]]
    from_the_scan = [action for action in after["action_plan"] if not action["finding_refs"]]
    assert [action["title"] for action in from_the_scan] == (
        [aw.TITLES[aw.UNREAD_FILES]] if advisor.binary_files(before["scan_status"]) else [])
    assert len(from_findings) == len(before["action_plan"])
    for was, now in zip(before["action_plan"], from_findings):      # both in rank order, so the order is compared
        for field in GROUPING:
            assert now[field] == was[field], (was["title"], field)


def test_the_launch_verdict_is_unchanged(before):
    assert rerun(before)["verdict"] == before["verdict"]


# ---------------------------------------------------------------------------
# And the four sentences did change
# ---------------------------------------------------------------------------

def test_a_storage_line_never_uses_the_route_notice_sentence(before):
    after = rerun(before)

    for finding in after["findings"]:
        resolve = finding["resolve_by"] or {}
        if resolve.get("kind") == jw.NOTICE_AT_COLLECTION and any(
                pointer.get("key") == "storage_hints" for pointer in finding["evidence"]):
            assert resolve["fact"].startswith("people were told, when the data kept at"), finding["finding_ref"]
    for action in after["action_plan"]:
        assert "told at Google Cloud" not in action["what_to_change"]
        assert "told at AWS" not in action["what_to_change"]


def test_the_in_kingdom_line_opens_only_an_action_about_where_data_is_held(before):
    after = rerun(before)

    for action in after["action_plan"]:
        opens_with_it = action["what_to_change"].startswith("Your data is held in")
        about_where = any(action["title"] == aw.TITLES[kind] for kind in aw.IN_KINGDOM_KINDS)
        if opens_with_it:
            assert about_where, action["title"]
        if action["title"] == aw.TITLES[jw.NOTICE_AT_COLLECTION]:
            assert not opens_with_it


def test_a_count_of_no_satisfied_duty_is_left_out_of_the_headline(before):
    after = rerun(before)
    satisfied = sum(1 for finding in after["findings"] if finding["verdict"] == jw.SATISFIED)

    assert "we could see evidence for" not in after["verdict_reason"]
    if satisfied == 0:
        assert "dut" not in after["verdict_reason"]
    elif satisfied == 1:
        # This test once expected "are met" whatever the count, and so pinned "one duty ... are met".
        assert "one duty we could confirm is met" in after["verdict_reason"]
    else:
        assert f"{satisfied} duties we could confirm are met" in after["verdict_reason"]


def test_the_headline_counts_the_numbered_things_to_confirm(before):
    after = rerun(before)
    confirmations = sum(1 for action in after["action_plan"] if action["kind"] == aw.CONFIRM)
    expected = "One thing to confirm" if confirmations == 1 else f"{confirmations} things to confirm"

    assert expected in after["verdict_reason"], after["verdict_reason"]


def test_the_generic_notice_bullet_is_dropped_beside_named_places(before):
    after = rerun(before)
    generic = jw.UNNAMED_FACTS[jw.NOTICE_AT_COLLECTION]

    for action in after["action_plan"]:
        lines = [line for line in action["what_to_change"].split("\n") if line.startswith("Confirm ")]
        if len(lines) > 1:
            assert f"Confirm {generic}." not in lines, action["title"]
