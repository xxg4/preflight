"""advise/agent.py: Agent 5, on the states Agents 3 and 4 wrote.

Agent 5 makes no model call, so nothing here is offline by arrangement: it simply has nothing to reach. The gate
above it does, and answers over an httpx MockTransport. Expected values are copied from EXPECTED_VERDICTS.md, signed
before any of Agent 4 or 5 was written.
"""

import ast
import copy
import json
from pathlib import Path

import pytest

from advise import agent as advisor
from advise import wording as w
from judge import agent as judge
from judge import wording as jw
from judge_helpers import REPOS, answer_key, load_state, offline, reply  # noqa: F401
from scanner import redact

BROKEN, CLEAN, FLASK = "broken_shop", "clean_shop", "flask_o_shop"

ACTION_KEYS = {"rank", "kind", "title", "severity", "effort", "what_to_change", "where", "finding_refs", "articles"}


@pytest.fixture
def advised(offline):
    """advised(repo, **script) runs Agents 4 and 5 over a saved state, the gate answering from that script."""
    def run(name: str, default=None, **script):
        offline(**script) if default is None else offline(default=default, **script)
        return advisor.run_advisor(judge.run_judge(load_state(name)))
    return run


def as_key_says(name: str):
    """A gate that answers each point the way the signed key says it should, so Agent 5 is checked against the key.

    Two things come from the key. The verdict -- except a violation, which is never the model's: a point the key
    calls violated is answered unclear here and the rule makes it a violation, exactly as in a real run. And any
    article the key says the gate must drop, such as the LAW 29(1) that a plain phone column drew on Flask-O-shop:
    keeping it would claim a transfer that does not exist, and a script that kept it would not be testing the key.
    """
    wanted = {point["finding_ref"]: point for point in answer_key()["repos"][name]["points"]}

    def script(payload: dict) -> dict:
        point = wanted.get(payload["point"]["finding_ref"], {})
        verdict = point.get("verdict", jw.UNCLEAR)
        if verdict == jw.VIOLATED:
            verdict = jw.UNCLEAR
        drop = point.get("must_drop", "").replace("LAW ", "Article ").replace("IR ", "Article ")
        return {"articles": [{"id": article["id"],
                              "applies": not (drop and drop in article["citation"]),
                              "why": "It binds here." if not drop else "It is about something this point is not."}
                             for article in payload["articles"]],
                "verdict": verdict, "summary": "Your code does this.",
                "unclear_because": ["The evidence does not settle it."] if verdict == jw.UNCLEAR else []}
    return script


def actions_of(state: dict, title_starts: str) -> dict:
    found = [action for action in state["action_plan"] if action["title"].startswith(title_starts)]
    assert len(found) == 1, f"{title_starts!r} names {len(found)} actions"
    return found[0]


def judged(findings: list[dict], statuses: dict | None = None) -> dict:
    """The smallest state Agent 5 will accept, for the verdict rule's own branches."""
    return {"findings": findings,
            "judge_status": {"points": statuses if statuses is not None
                             else {f["finding_ref"]: "judged" for f in findings}}}


def finding(ref: str, verdict: str, severity: str, kind: str = "notice_at_collection", rule=None) -> dict:
    return {"finding_ref": ref, "verdict": verdict, "severity": severity, "status": "judged", "searched_again": 0,
            "summary": "", "basis": "rule" if rule else "model", "rule": rule, "articles": [],
            "articles_dropped": [], "evidence": [], "unclear_because": [],
            "resolve_by": {"kind": kind, "fact": "something", "about": None} if verdict == jw.UNCLEAR else None}


# ---------------------------------------------------------------------------
# Append-only
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", REPOS)
def test_agent_5_adds_four_keys_and_edits_nothing(advised, name):
    after = advised(name, default=as_key_says(name))

    added = set(after) - set(load_state(name)) - set(judge.JUDGE_KEYS)
    assert added == set(advisor.ADVISOR_KEYS)
    assert {key: after[key] for key in load_state(name)} == load_state(name)


def test_the_state_it_is_given_is_not_changed(offline):
    """Every agent returns a new state rather than editing the one it was handed."""
    offline()
    given = judge.run_judge(load_state(CLEAN))
    untouched = copy.deepcopy(given)

    advisor.run_advisor(given)

    assert given == untouched


def test_a_state_agent_4_has_not_judged_is_refused():
    with pytest.raises(ValueError, match="no findings"):
        advisor.run_advisor(load_state(BROKEN))


def test_a_state_that_already_has_a_plan_is_refused(advised):
    once = advised(BROKEN)

    with pytest.raises(ValueError, match="runs once per state"):
        advisor.run_advisor(once)


def test_tracing_being_on_builds_no_plan_and_does_not_call_it_clean(monkeypatch, advised, caplog):
    monkeypatch.setattr(advisor, "_tracing_v2_is_enabled", lambda: True)

    with caplog.at_level("ERROR"):
        after = advised(CLEAN)

    assert after["action_plan"] == []
    assert after["verdict"] == w.REVIEW
    assert after["disclaimer"] == w.DISCLAIMER
    assert "LangSmith tracing is on" in caplog.text


# ---------------------------------------------------------------------------
# Actions merge by fix, not by finding
# ---------------------------------------------------------------------------

def test_one_vendor_found_in_two_manifests_is_one_action(advised):
    """stripe is in both Pipfile and requirements.txt. A per-point count is not a per-vendor count."""
    after = advised(FLASK, default=as_key_says(FLASK))

    action = actions_of(after, "Document what protects")
    assert "stripe at Pipfile:22" in action["finding_refs"]
    assert "stripe at requirements.txt:34" in action["finding_refs"]


def test_the_routes_nobody_was_asked_about_are_one_action(advised):
    after = advised(FLASK, default=as_key_says(FLASK))

    action = actions_of(after, "Settle who can reach")
    assert sorted(ref.split(" at ")[0] for ref in action["finding_refs"]) == \
        ["POST /admin/add", "POST /admin/edit/<string:type>/<int:id>", "POST /stripe-webhook"]


def test_the_identifier_fields_are_one_action(advised):
    after = advised(FLASK, default=as_key_says(FLASK))

    action = actions_of(after, "Delete personal data")
    assert [ref.split(" at ")[0] for ref in action["finding_refs"]] == ["name", "email", "phone"]


def test_one_transfer_is_one_assessment_however_many_lines_name_it(advised):
    """broken_shop names eu-west-1 on three lines and reaches it through two packages. That is one assessment."""
    after = advised(BROKEN, default=as_key_says(BROKEN))

    action = actions_of(after, "Document what protects")
    assert len(action["finding_refs"]) == 5
    assert action["severity"] == jw.HIGH


def test_a_satisfied_finding_gives_no_action(advised):
    """There is nothing to do about a duty we found evidence for."""
    after = advised(CLEAN, default=as_key_says(CLEAN))

    satisfied = {f["finding_ref"] for f in after["findings"] if f["verdict"] == jw.SATISFIED}
    assert satisfied
    for action in after["action_plan"]:
        assert satisfied.isdisjoint(action["finding_refs"])


@pytest.mark.parametrize("name", REPOS)
def test_every_finding_that_is_not_satisfied_appears_in_exactly_one_action(advised, name):
    after = advised(name, default=as_key_says(name))

    listed = [ref for action in after["action_plan"] for ref in action["finding_refs"]]
    assert sorted(listed) == sorted(f["finding_ref"] for f in after["findings"]
                                    if f["verdict"] != jw.SATISFIED)
    assert len(listed) == len(set(listed))


def test_merging_never_buries_the_most_serious_finding():
    plan = advisor._plan([finding("a", jw.UNCLEAR, jw.MEDIUM), finding("b", jw.UNCLEAR, jw.HIGH)], judged([]))

    assert len(plan) == 1 and plan[0]["severity"] == jw.HIGH


# ---------------------------------------------------------------------------
# Order, effort and shape
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", REPOS)
def test_the_plan_is_ordered_by_severity_then_effort(advised, name):
    after = advised(name, default=as_key_says(name))

    order = [(advisor.SEVERITY_ORDER[action["severity"]], advisor.EFFORT_ORDER[action["effort"]])
             for action in after["action_plan"]]
    assert order == sorted(order)
    assert [action["rank"] for action in after["action_plan"]] == list(range(1, len(order) + 1))


def test_effort_comes_from_the_table_and_never_from_the_model(advised):
    after = advised(BROKEN, default=as_key_says(BROKEN))

    assert actions_of(after, "Document what protects")["effort"] == w.LARGE
    assert actions_of(after, "Find out which region")["effort"] == w.SMALL
    assert actions_of(after, "Tell people what you collect")["effort"] == w.MEDIUM


def test_a_quick_win_comes_first_inside_its_severity(advised):
    """Severity is how much it matters; effort is how much work it is. Inside a severity, the cheap one first."""
    plan = advisor._plan([finding("slow", jw.UNCLEAR, jw.HIGH, kind="transfer_safeguards"),
                          finding("quick", jw.UNCLEAR, jw.HIGH, kind="storage_location")], judged([]))

    assert [action["finding_refs"][0] for action in plan] == ["quick", "slow"]


@pytest.mark.parametrize("name", REPOS)
def test_every_action_has_exactly_the_contract_keys(advised, name):
    after = advised(name, default=as_key_says(name))

    for action in after["action_plan"]:
        assert set(action) == ACTION_KEYS, action["title"]
        assert action["kind"] in (w.FIX, w.CONFIRM)
        assert action["effort"] in w.EFFORTS
        assert action["severity"] in jw.SEVERITIES and action["severity"] != jw.NONE
        assert action["title"] and action["what_to_change"]


@pytest.mark.parametrize("name", REPOS)
def test_every_action_names_findings_that_exist(advised, name):
    after = advised(name, default=as_key_says(name))

    refs = {f["finding_ref"] for f in after["findings"]}
    for action in after["action_plan"]:
        assert set(action["finding_refs"]) <= refs, action["title"]


def test_an_action_names_the_file_and_line_to_change(advised):
    after = advised(BROKEN, default=as_key_says(BROKEN))

    action = actions_of(after, "Keep only the fields")
    assert action["where"] == [{"source": "models/user.py", "line": 12}]


def test_a_fix_names_the_line_the_rule_read_even_though_the_point_is_an_answer(advised):
    """The legal-basis point's own evidence is the founder's answer, which has no line. The rule read
    requirements.txt:4, so the fix says where to make the change."""
    after = advised(BROKEN, default=as_key_says(BROKEN))

    action = actions_of(after, "Get consent for product analytics")
    assert action["kind"] == w.FIX
    assert action["where"] == [{"source": "requirements.txt", "line": 4}]


def test_a_thing_to_confirm_about_the_founders_answer_names_no_line_of_code(offline):
    """A thing to confirm names the line of what its resolve_by is about, and the founder's own answer has none, so the
    report names the question it rests on instead, never the first line its point cites: on clean_shop's legal-basis
    check that would be .env.example:8, its GCS_BUCKET setting, because a consent basis cites the consent lines. The
    committed scored state has no consent lines on that point, so this reads the state the fourth measurement rebuilt
    with the current evidence."""
    offline()
    state = json.loads((Path(__file__).resolve().parents[2] / "evaluation" / "inputs" / "fourth" / "clean_shop.agent3.json")
                       .read_text(encoding="utf-8"))

    after = advisor.run_advisor(judge.run_judge(state))

    action = actions_of(after, "Check your legal basis covers every use")
    [finding] = [f for f in after["findings"] if f["finding_ref"] in action["finding_refs"]]
    assert finding["resolve_by"]["about"] == {"key": "answers", "index": 1, "part_id": "legal_basis"}
    assert {"key": "consent_signals.evidence", "index": 0, "source": ".env.example", "line": 8} in finding["evidence"]
    assert (action["kind"], action["where"]) == (w.CONFIRM, [])
    others = [other for other in after["action_plan"] if other["finding_refs"] and other is not action]
    assert others and all(other["where"] for other in others)      # every other item still names its lines


def test_an_action_carries_the_articles_behind_it_without_repeating_one(advised):
    after = advised(BROKEN, default=as_key_says(BROKEN))

    action = actions_of(after, "Document what protects")
    assert action["articles"] == list(dict.fromkeys(action["articles"]))
    assert any("Transfer Regulation" in display for display in action["articles"])


def test_what_to_change_carries_each_findings_own_thing_to_confirm(advised):
    after = advised(BROKEN, default=as_key_says(BROKEN))

    lines = actions_of(after, "Document what protects")["what_to_change"].split("\n")
    assert lines[0].startswith("Before personal data leaves the Kingdom")
    assert sum(line.startswith("Confirm ") for line in lines) == 3      # two vendors and the eu-west-1 lines
    assert any('(you said: "United States, Mixpanel\'s default")' in line for line in lines)


# ---------------------------------------------------------------------------
# In-Kingdom storage is stated as confirmed, first
# ---------------------------------------------------------------------------

def test_an_in_kingdom_action_says_so_with_its_city_before_anything_unclear(advised):
    """A founder must never read a list of things to confirm as doubt about where their data is."""
    after = advised(CLEAN, default=as_key_says(CLEAN))

    action = actions_of(after, "Put written agreements")
    first = action["what_to_change"].split("\n")[0]
    assert first.startswith("Your data is held in Dammam, inside Saudi Arabia")
    assert first.index("Dammam") < action["what_to_change"].index("Confirm ")


def test_an_action_with_no_in_kingdom_line_does_not_claim_one(advised):
    after = advised(BROKEN, default=as_key_says(BROKEN))

    for action in after["action_plan"]:
        assert "inside Saudi Arabia" not in action["what_to_change"].split("\n")[0]


# ---------------------------------------------------------------------------
# The launch verdict
# ---------------------------------------------------------------------------

def test_a_high_severity_violation_says_not_ready():
    decided = advisor._verdict([finding("a", jw.VIOLATED, jw.HIGH, rule="purpose_beyond_basis")],
                               judged([finding("a", jw.VIOLATED, jw.HIGH)])["judge_status"])

    assert decided["verdict"] == w.NOT_READY
    assert "One violation at high severity" in decided["verdict_reason"]


def test_a_violation_below_high_says_review():
    found = [finding("a", jw.VIOLATED, jw.MEDIUM)]

    assert advisor._verdict(found, judged(found)["judge_status"])["verdict"] == w.REVIEW


def test_a_high_severity_unclear_says_review_and_never_not_ready():
    """We will not tell a founder they cannot launch on something we could not determine."""
    found = [finding("a", jw.UNCLEAR, jw.HIGH)]

    decided = advisor._verdict(found, judged(found)["judge_status"])
    assert decided["verdict"] == w.REVIEW
    assert "one high-severity point we could not settle" in decided["verdict_reason"]


def test_only_medium_and_low_unclears_say_no_major_issues():
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM), finding("b", jw.UNCLEAR, jw.LOW),
             finding("c", jw.SATISFIED, jw.NONE)]

    assert advisor._verdict(found, judged(found)["judge_status"])["verdict"] == w.NO_MAJOR_ISSUES


def test_everything_satisfied_says_no_major_issues():
    found = [finding("a", jw.SATISFIED, jw.NONE)]

    assert advisor._verdict(found, judged(found)["judge_status"])["verdict"] == w.NO_MAJOR_ISSUES


@pytest.mark.parametrize("status", ["failed", "not_run"])
def test_a_point_that_was_never_judged_can_never_read_as_a_clean_bill_of_health(status):
    """A run where points failed and the rest came back clean must not say No major issues found: that is the
    failure scan_status exists to prevent, one agent further down."""
    found = [finding("a", jw.SATISFIED, jw.NONE), finding("b", jw.UNCLEAR, jw.MEDIUM)]

    decided = advisor._verdict(found, {"points": {"a": "judged", "b": status}})

    assert decided["verdict"] == w.REVIEW
    assert "not a clean bill of health" in decided["verdict_reason"]


def test_a_count_of_none_is_said_by_leaving_it_out():
    """No satisfied duty: the line ends at the things to confirm and says nothing about duties at all."""
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM)]

    reason = advisor._verdict(found, judged(found)["judge_status"])["verdict_reason"]

    assert "dut" not in reason and reason.endswith("One thing to confirm.")


def test_a_satisfied_duty_is_counted_plainly():
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM), finding("b", jw.SATISFIED, jw.NONE),
             finding("c", jw.SATISFIED, jw.NONE)]

    reason = advisor._verdict(found, judged(found)["judge_status"])["verdict_reason"]

    assert reason.endswith("One thing to confirm; 2 duties we could confirm are met.")


def test_the_headline_counts_numbered_items_when_told_how_many():
    """Three unclear findings grouped into one action are one thing to confirm, not three."""
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM), finding("b", jw.UNCLEAR, jw.MEDIUM),
             finding("c", jw.UNCLEAR, jw.MEDIUM)]

    reason = advisor._verdict(found, judged(found)["judge_status"], things_to_confirm=1)["verdict_reason"]

    assert "One thing to confirm" in reason and "3 things" not in reason


# ---------------------------------------------------------------------------
# The answer key, and the disclaimer
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", REPOS)
def test_the_launch_verdict_matches_the_signed_key(advised, name):
    after = advised(name, default=as_key_says(name))

    assert after["verdict"] == answer_key()["repos"][name]["launch_verdict"]


def test_clean_shop_is_never_told_it_is_not_ready_to_launch(advised):
    """Whatever the gate says about its articles, nothing in that repo can reach a high severity."""
    for script in (as_key_says(CLEAN), None):
        after = advised(CLEAN, default=script) if script else advised(CLEAN)
        assert after["verdict"] != w.NOT_READY


@pytest.mark.parametrize("name", REPOS)
def test_every_report_carries_the_same_disclaimer(advised, name):
    after = advised(name, default=as_key_says(name))

    assert after["disclaimer"] == w.DISCLAIMER
    assert "not legal advice" in after["disclaimer"]
    assert "never that you comply" in after["disclaimer"]


@pytest.mark.parametrize("name", REPOS)
def test_nothing_agent_5_wrote_holds_a_secret(advised, name):
    after = advised(name, default=as_key_says(name))

    assert redact.unredacted({key: after[key] for key in advisor.ADVISOR_KEYS}) == []


# ---------------------------------------------------------------------------
# What Agent 5 may import
# ---------------------------------------------------------------------------

NETWORK_AND_PROCESS_MODULES = {"subprocess", "socket", "ssl", "urllib", "http", "httpx", "requests", "ftplib",
                               "smtplib", "xmlrpc", "multiprocessing", "asyncio", "webbrowser", "pty", "git",
                               "pygit2", "dulwich"}


def test_agent_5_makes_no_model_call_and_reaches_no_network():
    imported: dict[str, set[str]] = {}
    for module in sorted(Path(advisor.__file__).resolve().parent.glob("*.py")):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                imported.setdefault(name.split(".")[0], set()).add(module.name)

    forbidden = NETWORK_AND_PROCESS_MODULES | {"openai", "langsmith", "numpy", "faiss", "jsonschema"}
    assert {name: files for name, files in imported.items() if name in forbidden} == {}
    assert imported["langchain_core"] == {"agent.py"}       # behind the tracing guard


# ---------------------------------------------------------------------------
# An all-clear needs a full read
# ---------------------------------------------------------------------------

FINDERS_AND_MORE = ("collect_files", "personal_data_fields", "third_party_sdks", "collection_endpoints",
                    "consent_signals", "storage_hints", "interpret")
UNREAD_ROUTES = {"tool": "collection_endpoints", "source": "app.py",
                 "reason": "unreadable: routes registered by add_resource() on lines 418, 419 aren't read"}
TOO_BIG = {"tool": "collect_files", "source": "app/generated.py",
           "reason": "unreadable: skipped, 2400000 bytes is over the 2000000-byte limit"}


def database_skip(source: str = "instance/database.db") -> dict:
    from scanner.collect import BINARY_SKIP
    return {"tool": "collect_files", "source": source, "reason": f"unreadable: {BINARY_SKIP}"}


def read(tools: dict | None = None, skipped=()) -> dict:
    """A scan_status: every tool ok unless named, and the skipped entries given."""
    return {"tools": {**dict.fromkeys(FINDERS_AND_MORE, "ok"), **(tools or {})}, "skipped": list(skipped)}


def test_a_finder_that_did_not_read_everything_blocks_the_all_clear():
    """The clinic repo, where nothing else stood in the way: every point unclear at medium, and ten routes unread."""
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM)]

    decided = advisor._verdict(found, judged(found)["judge_status"],
                               scan_status=read({"collection_endpoints": "partial"}, [UNREAD_ROUTES]))

    assert decided["verdict"] == w.REVIEW
    assert decided["verdict_reason"].startswith(
        "We could not read all of your code: the scan for routes that collect data could not fully read app.py. So "
        "this is not a clean bill of health: it is as far as we could read.")


def test_a_skipped_binary_file_does_not_block_the_all_clear():
    """A database file is not code any finder was meant to read (the user's decision): it is listed, not blocking."""
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM)]

    decided = advisor._verdict(found, judged(found)["judge_status"],
                               scan_status=read({"collect_files": "partial"}, [database_skip()]))

    assert decided["verdict"] == w.NO_MAJOR_ISSUES
    assert "could not read" not in decided["verdict_reason"]


def test_code_the_collector_could_not_read_blocks_the_all_clear():
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM)]

    decided = advisor._verdict(found, judged(found)["judge_status"],
                               scan_status=read({"collect_files": "partial"}, [TOO_BIG, database_skip()]))

    assert decided["verdict"] == w.REVIEW
    assert "We could not read all of your code: app/generated.py could not be read at all." in decided["verdict_reason"]
    assert "database.db" not in decided["verdict_reason"]


def test_a_finder_with_no_status_counts_as_not_having_read():
    """A missing status is not evidence of a full read."""
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM)]
    status = read()
    del status["tools"]["storage_hints"]

    decided = advisor._verdict(found, judged(found)["judge_status"], scan_status=status)

    assert decided["verdict"] == w.REVIEW
    assert "the scan for where data is stored did not complete" in decided["verdict_reason"]


def test_a_high_violation_still_says_not_ready_and_names_what_was_not_read():
    found = [finding("a", jw.VIOLATED, jw.HIGH, rule="purpose_beyond_basis")]

    decided = advisor._verdict(found, judged(found)["judge_status"],
                               scan_status=read({"collection_endpoints": "partial"}, [UNREAD_ROUTES]))

    assert decided["verdict"] == w.NOT_READY
    assert "We could not read all of your code" in decided["verdict_reason"]


def test_a_full_read_changes_nothing():
    found = [finding("a", jw.UNCLEAR, jw.MEDIUM)]

    assert advisor._verdict(found, judged(found)["judge_status"], scan_status=read()) == \
        advisor._verdict(found, judged(found)["judge_status"])


def test_a_skipped_binary_file_is_listed_under_things_to_confirm():
    state = {**judged([]), "scan_status": read({"collect_files": "partial"}, [database_skip()])}

    [action] = advisor._plan([], state)

    assert (action["kind"], action["title"], action["severity"], action["effort"]) == (
        w.CONFIRM, "Check the files the scan could not read", jw.LOW, w.SMALL)
    assert action["where"] == [] and action["finding_refs"] == [] and action["articles"] == []
    assert action["what_to_change"].split(chr(10))[1:] == [
        "Confirm instance/database.db holds no real person's data, or it is taken out of the repository."]


@pytest.mark.parametrize("sources, opening", [
    (["app/test.db"], "The scan skipped this file because it is binary, so nothing in it was read. "),
    (["app/test.db", "instance/database.db"],
     "The scan skipped these files because they are binary, so nothing in them was read. "),
])
def test_the_skipped_binary_files_sentence_agrees_with_how_many_there_are(sources, opening):
    """One binary file, Flask-O-shop's app/test.db, is never "these files because they are binary"."""
    state = {**judged([]), "scan_status": read({"collect_files": "partial"}, [database_skip(s) for s in sources])}

    [action] = advisor._plan([], state)

    change = action["what_to_change"].split(chr(10))[0]
    assert change.startswith(opening) and "{" not in change
    assert change.endswith("anyone who can read the repository can read it too.")


def test_a_binary_file_is_recognised_in_agent_1s_own_words(tmp_path):
    """No copy of the collector's message: the scan's own skipped entry is what Agent 5 reads."""
    from helpers import write_bytes
    from scanner import agent as scanner

    write_bytes(tmp_path, "instance/database.db", b"SQLite format 3\x00" + bytes(64))
    write_bytes(tmp_path, "app.py", b"print('hello')\n")

    status = scanner.scan_repo(tmp_path)["scan_status"]

    assert advisor.binary_files(status) == ["instance/database.db"]
    assert advisor.unread_code(status) == []


def test_flask_o_shops_skipped_test_db_is_listed_and_its_launch_verdict_holds(advised):
    """Flask-O-shop's collector skipped app/test.db, a binary file. The keyed verdict is unchanged; the file is one
    more thing to confirm (the signed key's prose still says four confirmations: reported to the user, not edited)."""
    after = advised(FLASK, default=as_key_says(FLASK))

    assert after["verdict"] == "Review before launch"
    listed = [action for action in after["action_plan"] if action["title"] == "Check the files the scan could not read"]
    assert len(listed) == 1 and "Confirm app/test.db holds no real person's data" in listed[0]["what_to_change"]


def test_every_resolve_by_kind_has_a_title_a_change_and_an_effort():
    """A kind Agent 4 can choose that Agent 5 cannot name would print the catch-all title for a real duty."""
    for kind in jw.KIND_PRIORITY:
        assert kind in w.TITLES and kind in w.CHANGES and kind in w.EFFORT, kind
    assert w.TITLES[jw.HEALTH_DATA_CONTROLS] == "Put the extra controls for health data in place"


@pytest.mark.parametrize("confirmations, satisfied, line", [
    (3, 1, "3 things to confirm; one duty we could confirm is met."),
    (3, 2, "3 things to confirm; 2 duties we could confirm are met."),
    (0, 1, "Nothing left to confirm; one duty we could confirm is met."),
    (0, 2, "Nothing left to confirm; 2 duties we could confirm are met."),
    (1, 0, "One thing to confirm."),
    (0, 0, "Nothing left to confirm."),
])
def test_the_verdict_lines_count_agrees_with_its_verb(confirmations, satisfied, line):
    """One duty "is met", never "are met", and a single thing to confirm begins its sentence with a capital."""
    assert advisor._rest(confirmations, satisfied) == line


# ---------------------------------------------------------------------------
# Every violation gets a concrete fix
# ---------------------------------------------------------------------------
#
# A founder may answer that no legal basis applies, and the model may call the legal-basis point violated with no rule
# behind it. Such a violation still gets a concrete fix, never "Look at these points yourself": "there is nothing for
# us to recommend".

def a_violation(state: dict, ref_starts: str, articles: list[tuple]) -> dict:
    """A violation the model found with no rule behind it, on one of the state's own points, citing these articles."""
    point = next(point for point in state["legal_points"] if point["finding_ref"].startswith(ref_starts))
    found = finding(point["finding_ref"], jw.VIOLATED, jw.MEDIUM)
    found["evidence"] = point["evidence"]
    found["articles"] = [{"match_id": None, "citation": {"doc": doc, "article": article, "paragraph": paragraph},
                          "display": f"{doc} {article}", "why": "It binds here.", "text": ""}
                         for doc, article, paragraph in articles]
    return found


def answering_basis(state: dict, choice: str) -> dict:
    state = copy.deepcopy(state)
    for answer in state["answers"]:
        for part in answer["parts"]:
            if (answer["question_id"], part["part_id"]) == ("processing_basics", "legal_basis"):
                part.update(status="answered", choice=choice, text="")
    return state


@pytest.mark.parametrize("choice", ["none_apply", "not_sure"])
def test_no_legal_basis_is_a_fix_that_says_to_choose_one_before_processing(choice):
    state = answering_basis(load_state(BROKEN), choice)

    plan = advisor._plan([a_violation(state, "legal basis answered", [("LAW", 5, 1)])], state)

    assert [(action["kind"], action["title"]) for action in plan] == [(w.FIX, w.FIX_TITLES[w.NO_LEGAL_BASIS])]
    change = plan[0]["what_to_change"]
    assert "cannot be processed" in change and "explicit consent" in change and "before" in change
    assert change != w.CHANGES[""]


def test_a_retention_violation_is_a_fix_to_set_a_period_and_delete():
    """flask-base's first_name: its articles were IR 8(1), IR 8(2) and LAW 18(2), with LAW 12 beside them. The duty
    most of its articles state is retention, so that is the fix, though notice ranks higher as a thing to confirm."""
    state = load_state(BROKEN)
    violated = a_violation(state, "email at", [("IR", 8, 1), ("IR", 8, 2), ("LAW", 18, 2), ("LAW", 12, None)])

    plan = advisor._plan([violated], state)

    assert [(action["kind"], action["title"]) for action in plan] == [(w.FIX, w.FIX_TITLES["retention_practice"])]
    assert "retention period" in plan[0]["what_to_change"]
    assert plan[0]["where"] == [{"source": "models/user.py", "line": 10}]


@pytest.mark.parametrize("articles, kind", [
    ([("LAW", 12, None)], "notice_at_collection"),
    ([("TRANSFER", 4, 2), ("LAW", 18, 2)], "transfer_safeguards"),        # a tie goes to the higher-priority duty
    ([], "notice_at_collection"),                                         # no article: the point kind's default
])
def test_any_other_violation_is_a_fix_named_for_the_duty_its_articles_state(articles, kind):
    state = load_state(BROKEN)

    plan = advisor._plan([a_violation(state, "email at", articles)], state)

    assert [(action["kind"], action["title"]) for action in plan] == [(w.FIX, w.FIX_TITLES[kind])]
    assert plan[0]["what_to_change"] == w.CHANGES[kind]


def test_no_fix_in_any_saved_run_is_left_with_nothing_to_recommend():
    """Agent 5 run again on every saved run: no fix is the generic "Look at these points yourself", or the fix
    title kept for a violation no article names a change for."""
    runs = sorted((judge_helpers_project().parent / "evaluation" / "runs").rglob("*.json"))
    fixes = [action for path in runs if path.stem.isdigit()
             for action in rerun_advisor(path)["action_plan"] if action["kind"] == w.FIX]
    assert fixes and not [action for action in fixes
                          if action["title"] in (w.TITLES[""], w.FIX_TITLES[""])
                          or action["what_to_change"] in (w.CHANGES[""], w.FIX_CHANGES[""])]


def judge_helpers_project() -> Path:
    from judge_helpers import PROJECT
    return PROJECT


def rerun_advisor(path: Path) -> dict:
    import json
    state = json.loads(path.read_text(encoding="utf-8"))
    return advisor.run_advisor({key: value for key, value in state.items() if key not in advisor.ADVISOR_KEYS})


# ---------------------------------------------------------------------------
# A fix never shares a title with a thing to confirm
# ---------------------------------------------------------------------------

def test_every_duty_has_a_fix_title_of_its_own():
    kinds = set(jw.KIND_PRIORITY) | set(jw.KIND_DEFAULTS.values())
    assert not [kind for kind in kinds if not w.FIX_TITLES.get(kind)]
    fixes = {title for title in w.FIX_TITLES.values() if title}
    confirmations = set(w.TITLES.values()) | set(w.TITLES_NO_BASIS.values())
    assert fixes.isdisjoint(confirmations)


def test_a_violation_and_an_unclear_point_on_the_same_duty_read_as_two_different_things():
    """NauticalTours printed "Tell people what you collect and why, where you collect it" as fix 2 and again as
    confirmation 4."""
    state = load_state(BROKEN)
    violated = a_violation(state, "email at", [("LAW", 12, None)])
    unclear = finding("phone at models/user.py:11", jw.UNCLEAR, jw.MEDIUM, kind=jw.NOTICE_AT_COLLECTION)

    plan = advisor._plan([violated, unclear], state)

    titles = [action["title"] for action in plan]
    assert len(titles) == len(set(titles)) == 2
    assert titles == [w.FIX_TITLES[jw.NOTICE_AT_COLLECTION], w.TITLES[jw.NOTICE_AT_COLLECTION]]


def test_a_route_the_founder_says_is_unprotected_is_a_fix_to_add_the_check():
    state = load_state(BROKEN)
    violated = a_violation(state, "POST /api/v1/signup", [("LAW", 19, None), ("IR", 23, None)])
    violated["rule"] = jw.RULE_ROUTE_NOT_PROTECTED

    [action] = advisor._plan([violated], state)

    assert (action["kind"], action["title"], action["effort"]) == (w.FIX, w.FIX_TITLES["route_not_protected"],
                                                                   w.SMALL)
    assert "sign" in action["what_to_change"] and action["where"] == [{"source": "app/routes.py", "line": 19}]


@pytest.mark.parametrize("choice, title", [("not_sure", w.TITLES_NO_BASIS[jw.LEGAL_BASIS_EVIDENCE]),
                                           ("none_apply", w.TITLES_NO_BASIS[jw.LEGAL_BASIS_EVIDENCE]),
                                           ("contract_or_law", w.TITLES[jw.LEGAL_BASIS_EVIDENCE])])
def test_the_legal_basis_confirmation_never_presumes_a_basis_the_founder_did_not_give(choice, title):
    """microblog's founder answered "We're not sure", and the report said "Check your legal basis covers every use"."""
    state = answering_basis(load_state(BROKEN), choice)
    unclear = finding("legal basis answered: contract_or_law", jw.UNCLEAR, jw.HIGH, kind=jw.LEGAL_BASIS_EVIDENCE)

    [action] = advisor._plan([unclear], state)

    assert action["title"] == title


# ---------------------------------------------------------------------------
# A bundled library is not unread code
# ---------------------------------------------------------------------------

def bundled(source: str, library: str = "CKEditor") -> dict:
    from scanner.collect import BUNDLED_SKIP
    return {"tool": "collect_files", "source": source, "reason": "unreadable: " + BUNDLED_SKIP.format(library=library)}


EVERY_FINDER_OK = {key: "ok" for key in w.FINDER_NAMES} | {"collect_files": "partial", "interpret": "ok"}


def test_a_bundled_library_does_not_hold_back_the_all_clear():
    """A bundled library, such as flask-base's app/static/ckeditor/ckeditor.js, is never named as unread code in the
    verdict line."""
    scan_status = {"tools": EVERY_FINDER_OK, "skipped": [bundled("app/static/ckeditor/ckeditor.js")]}

    assert advisor.unread_code(scan_status) == []
    assert advisor._verdict([], {"points": {}}, 1, scan_status)["verdict"] == w.NO_MAJOR_ISSUES


def test_a_theme_too_big_to_read_still_holds_back_the_all_clear():
    """A theme compiled from Bootstrap keeps its banner but not its name, so it stays unread code."""
    theme = {"tool": "collect_files", "source": "app/static/assets/css/soft-design-system.css",
             "reason": "unreadable: skipped, 375330 bytes is over the 204800-byte limit"}
    scan_status = {"tools": EVERY_FINDER_OK, "skipped": [theme, bundled("app/static/ckeditor/ckeditor.js")]}

    assert advisor.unread_code(scan_status) == [w.UNREAD_BY_COLLECTOR.format(
        files="app/static/assets/css/soft-design-system.css")]
    assert advisor._verdict([], {"points": {}}, 1, scan_status)["verdict"] == w.REVIEW


def test_each_bundled_library_is_one_thing_to_confirm_however_many_files_it_has():
    state = load_state(BROKEN)
    state["scan_status"] = {"tools": EVERY_FINDER_OK, "skipped": [
        bundled("app/static/ckeditor/ckeditor.js"), bundled("app/static/ckeditor/lang/ar.js"),
        bundled("app/static/ckeditor/plugins/link/dialogs/link.js"),
        bundled("app/static/css/bootstrap.css", "Bootstrap")]}

    [action] = [action for action in advisor._plan([], state) if action["title"] == w.TITLES[w.BUNDLED_LIBRARIES]]

    assert (action["kind"], action["severity"], action["finding_refs"], action["articles"]) == (
        w.CONFIRM, jw.LOW, [], [])
    assert action["what_to_change"].split("\n")[1:] == [
        "Confirm the Bootstrap file at app/static/css/bootstrap.css is the published library, with none of your "
        "own code in it.",
        "Confirm the CKEditor files under app/static/ckeditor/ (3 files) are the published library, with none of "
        "your own code in them."]


# ---------------------------------------------------------------------------
# The items the scan makes are low
# ---------------------------------------------------------------------------

def test_the_items_the_scan_makes_are_low_and_come_after_every_action_made_from_findings():
    """The binary files and the bundled libraries come from a fixed rule, the same on every run, and are minor: a medium
    action that is a lot of work still comes before them."""
    state = {**judged([]), "scan_status": read({"collect_files": "partial"},
                                               [database_skip(), bundled("app/static/ckeditor/ckeditor.js")])}
    slow = finding("eu-west-1 at .env:3", jw.UNCLEAR, jw.MEDIUM, kind=jw.TRANSFER_SAFEGUARDS)

    plan = advisor._plan([slow], state)

    assert [(action["title"], action["severity"], action["effort"]) for action in plan] == [
        (w.TITLES[jw.TRANSFER_SAFEGUARDS], jw.MEDIUM, w.LARGE),
        (w.TITLES[w.UNREAD_FILES], jw.LOW, w.SMALL),
        (w.TITLES[w.BUNDLED_LIBRARIES], jw.LOW, w.SMALL)]


def test_on_every_saved_run_only_the_scans_items_are_low_by_rule_and_no_launch_verdict_moves():
    """Agent 5 run again on every saved run. The findings are the saved ones, untouched; an action made from findings
    still takes the severity of the most serious of them, as Agent 4 recorded it (runs judged under the earlier
    severity rule hold low findings, and keep them); the items no finding is behind are low, and cite no article;
    and every launch verdict is the one saved."""
    runs = [path for path in sorted((judge_helpers_project().parent / "evaluation" / "runs").rglob("*.json"))
            if path.stem.isdigit()]
    from_the_scan = 0
    for path in runs:
        saved = json.loads(path.read_text(encoding="utf-8"))
        after = rerun_advisor(path)
        assert after["findings"] == saved["findings"], path
        assert after["verdict"] == saved["verdict"], path
        severity = {finding["finding_ref"]: finding["severity"] for finding in saved["findings"]}
        for action in after["action_plan"]:
            if action["finding_refs"]:
                most = min((severity[ref] for ref in action["finding_refs"]), key=advisor.SEVERITY_ORDER.get)
                assert action["severity"] == most, (path, action["title"])
            else:
                assert action["severity"] == jw.LOW and action["articles"] == [], (path, action["title"])
                from_the_scan += 1
    assert len(runs) >= 80 and from_the_scan >= 30


# ---------------------------------------------------------------------------
# A point not judged, whatever the cause, is never read as the all-clear
# ---------------------------------------------------------------------------

RATE_LIMITED = (429, {"error": {"message": "Rate limit reached for requests", "type": "requests", "param": None,
                                "code": "rate_limit_exceeded"}})
NO_CREDIT_LEFT = (429, {"error": {"message": "You exceeded your current quota, please check your plan and billing "
                                             "details.", "type": "insufficient_quota", "param": None,
                                  "code": "insufficient_quota"}})
SPEND_LIMITED = (429, {"error": {"message": "Your project has reached its configured enforced spend limit.",
                                 "type": "insufficient_quota", "param": None, "code": "project_spend_limit_exceeded"}})
SERVER_DOWN = (500, {"error": {"message": "server error", "type": "server_error"}})


def every_cause():
    import httpx

    from judge_helpers import CutOff, Refusal
    return [pytest.param(httpx.ReadTimeout, id="timeout"),
            pytest.param(httpx.ConnectError, id="connection-refused"),
            pytest.param(RATE_LIMITED, id="rate-limit-that-persists"),
            pytest.param(SERVER_DOWN, id="server-error"),
            pytest.param(NO_CREDIT_LEFT, id="no-credit"),
            pytest.param(SPEND_LIMITED, id="spend-limit"),
            pytest.param(CutOff('{"articles": ['), id="reply-cut-off"),
            pytest.param(Refusal("I can't help with that."), id="refusal"),
            pytest.param('{"not": "a judgment"}', id="reply-breaking-the-rules"),
            pytest.param("not json at all", id="reply-that-isnt-json")]


def test_with_every_point_judged_clean_shop_is_the_all_clear_the_tests_below_start_from(advised):
    assert advised(CLEAN, default=as_key_says(CLEAN))["verdict"] == w.NO_MAJOR_ISSUES


@pytest.mark.parametrize("cause", every_cause())
def test_a_point_not_judged_whatever_the_cause_is_never_the_all_clear(advised, cause):
    """One point of clean_shop's goes unjudged, and nothing else changes: not the verdict Agent 5 gives, not the
    report the terminal prints, not the report the page shows may read "No major issues found"."""
    import run_report
    from judge_helpers import slug
    from web import views
    first = load_state(CLEAN)["legal_points"][0]["finding_ref"]

    after = advised(CLEAN, default=as_key_says(CLEAN), **{slug(first): cause})

    assert after["judge_status"]["points"][first] == judge.FAILED
    assert after["verdict"] == w.REVIEW
    shown = views.report(after)
    assert shown["verdict"] == w.REVIEW and shown["not_judged"]["points"] == [first]
    printed = run_report.report(after)
    assert w.NO_MAJOR_ISSUES.upper() not in printed and "NOT JUDGED" in printed


def test_points_never_run_under_tracing_are_never_the_all_clear(advised, monkeypatch):
    monkeypatch.setattr(judge, "_tracing_v2_is_enabled", lambda: True)

    after = advised(CLEAN, default=as_key_says(CLEAN))

    assert set(after["judge_status"]["points"].values()) == {judge.NOT_RUN}
    assert after["verdict"] == w.REVIEW


def test_a_point_the_state_no_longer_builds_is_never_the_all_clear(offline):
    state = load_state(CLEAN)
    state["legal_unmatched"] = ["nothing at nowhere.py:1"]
    offline(default=as_key_says(CLEAN))

    after = advisor.run_advisor(judge.run_judge(state))

    assert after["judge_status"]["points"]["nothing at nowhere.py:1"] == judge.FAILED
    assert after["verdict"] == w.REVIEW


@pytest.mark.parametrize("status", advisor.UNJUDGED)
@pytest.mark.parametrize("found", [[], [finding("a", jw.SATISFIED, jw.NONE)], [finding("a", jw.UNCLEAR, jw.MEDIUM)]],
                         ids=["nothing-found", "every-duty-met", "a-medium-point-to-confirm"])
def test_the_verdict_rule_never_calls_a_run_with_a_point_not_judged_clean(status, found):
    """The rule itself, beside the runs above: any status that means a point was never judged holds the all-clear
    back, however clean the rest reads."""
    statuses = {f["finding_ref"]: "judged" for f in found} | {"never judged": status}

    decided = advisor._verdict(found, {"points": statuses}, scan_status=read())

    assert decided["verdict"] == w.REVIEW
