"""web/views.py: what the page shows, read from saved states. Presentation only, so every test here checks that a word,
an order or a place on the page is the one the state and the agents' own functions give.

Nothing here scans, clones or calls a model. The finished states are saved evaluation runs; a state whose Agent 5 keys
predate the current "where" rule is re-advised first, which is Python only.
"""

import copy
import json
import re
from pathlib import Path

import pytest

import run_report
from advise import wording as advice
from advise.agent import ADVISOR_KEYS, run_advisor
from clarify import display
from judge import rules
from judge import wording as jw
from judge_helpers import EVALUATION
from rag.corpus import get_article
from scanner.collect import BUNDLED_SKIP
from web import views
from web import wording as w

RUNS = EVALUATION / "runs"
FINISHED = {
    "broken_shop": RUNS / "fourth" / "broken_shop" / "1.json",
    "clean_shop": RUNS / "fourth" / "clean_shop" / "1.json",
    "flask_o_shop": RUNS / "fourth" / "flask_o_shop" / "1.json",
    "flask_realworld": RUNS / "realworld" / "1.json",
}


def load(name: str) -> dict:
    return json.loads(FINISHED[name].read_text(encoding="utf-8"))


def advised_again(state: dict) -> dict:
    """The state with Agent 5 run again by today's code: its keys taken off, which the append-only state allows."""
    return run_advisor({key: value for key, value in state.items() if key not in ADVISOR_KEYS})


@pytest.fixture(params=FINISHED, ids=list(FINISHED))
def finished(request) -> dict:
    return advised_again(load(request.param))


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def test_every_verdict_agent_5_can_give_has_its_colour():
    assert set(w.TONES) == set(advice.VERDICTS)


def test_the_verdict_and_its_line_are_agent_5s_own(finished):
    shown = views.report(finished)

    assert shown["verdict"] == finished["verdict"] and shown["verdict_reason"] == finished["verdict_reason"]
    assert shown["tone"] == w.TONES[finished["verdict"]]
    assert shown["disclaimer"] == finished["disclaimer"] == advice.DISCLAIMER


def test_fixes_come_first_then_the_things_to_confirm_numbered_as_run_report_numbers_them(finished):
    """run_report.py prints the fixes, then the confirmations, each in Agent 5's order, numbered as read."""
    printed = [line for line in run_report.report(finished).split("\n") if re.match(r"^\s*\d+\. \S", line)]
    items = [item for item in views.report(finished)["items"] if item["status"] != views.MET]

    assert [item["number"] for item in items] == list(range(1, len(items) + 1))
    assert [item["status"] for item in items] == sorted((item["status"] for item in items),
                                                        key=[views.FIX, views.CONFIRM].index)
    printed_titles = [line.split(". ", 1)[1].split("   [")[0] for line in printed]
    assert [title[:40] for title in printed_titles] == [item["title"][:40] for item in items]


def test_every_word_of_an_item_is_agent_5s_and_the_confirm_lines_stand_apart(finished):
    actions = {action["title"]: action for action in finished["action_plan"]}
    for item in views.report(finished)["items"]:
        if item["status"] == views.MET:
            continue
        lines = actions[item["title"]]["what_to_change"].split("\n")
        assert item["explanation"] == [line for line in lines if not line.startswith("Confirm ")]
        assert item["confirm"] == [line for line in lines if line.startswith("Confirm ")]
        assert (item["severity"], item["effort"]) == (actions[item["title"]]["severity"],
                                                      actions[item["title"]]["effort"])


def test_an_item_names_the_files_and_lines_agent_5_named(finished):
    actions = {action["title"]: action for action in finished["action_plan"]}
    for item in views.report(finished)["items"]:
        action = actions.get(item["title"])
        if action and action["where"]:
            assert item["where"] == [f"{place['source']}:{place['line']}" for place in action["where"]]
            assert item["where_note"] == ""


def test_an_item_resting_on_answers_alone_names_the_question_as_run_report_does():
    """clean_shop's legal-basis check has no line of code; the terminal names the question it rests on, and the page reads the same words through the same function."""
    state = advised_again(load("clean_shop"))
    [item] = [item for item in views.report(state)["items"] if item["title"] == advice.TITLES["legal_basis_evidence"]]

    assert item["where"] == []
    assert item["where_note"] == ('Your answers to question 2, "Which legal basis do you rely on to process it?" and '
                                  '"What is it used for? Name each use."')


def test_the_binary_file_the_scan_skipped_is_named_where_a_line_would_be():
    state = advised_again(load("flask_o_shop"))
    [item] = [item for item in views.report(state)["items"] if item["title"] == advice.TITLES[advice.UNREAD_FILES]]

    assert item["where"] == ["app/test.db"] and item["law"] == [] and item["findings"] == 0


def test_a_bundled_library_is_named_once_by_its_folder():
    state = load("clean_shop")
    state["scan_status"] = copy.deepcopy(state["scan_status"])
    for name in ("ckeditor.js", "lang/en.js"):
        state["scan_status"]["skipped"].append({"tool": "collect_files", "source": f"app/static/ckeditor/{name}",
                                                "reason": "unreadable: " + BUNDLED_SKIP.format(library="CKEditor")})
    state = advised_again(state)

    [item] = [item for item in views.report(state)["items"]
              if item["title"] == advice.TITLES[advice.BUNDLED_LIBRARIES]]
    assert item["where"] == ["app/static/ckeditor/ (2 files)"]


def test_an_item_the_scan_made_cites_no_article_and_its_law_box_says_why():
    """The binary files and the bundled libraries are about what the scan could read, not a duty under the Law: one plain line where an article would be, on those two items and no other."""
    state = load("flask_o_shop")
    state["scan_status"] = copy.deepcopy(state["scan_status"])
    state["scan_status"]["skipped"].append({"tool": "collect_files", "source": "app/static/ckeditor/ckeditor.js",
                                            "reason": "unreadable: " + BUNDLED_SKIP.format(library="CKEditor")})
    shown = views.report(advised_again(state))["items"]

    made = [item for item in shown if item["title"] in views.FROM_THE_SCAN]
    assert [item["title"] for item in made] == [advice.TITLES[advice.UNREAD_FILES],
                                                advice.TITLES[advice.BUNDLED_LIBRARIES]]
    assert all(item["law"] == [] and item["law_note"] == w.NO_ARTICLE_FROM_THE_SCAN for item in made)
    assert all(item["law_note"] == "" for item in shown if item not in made)
    assert w.NO_ARTICLE_FROM_THE_SCAN == ("No article applies — this is about what the scan could read, not a duty "
                                          "under the Law.")


def test_an_article_never_reaches_an_item_the_scan_made_even_if_its_action_named_one():
    """An item's law is only ever the articles the Judge kept on its findings, and no finding is behind these, so an
    article written into the action by some later mistake still shows nothing."""
    state = advised_again(load("flask_o_shop"))
    [action] = [action for action in state["action_plan"] if views.from_the_scan(action)]
    action["articles"] = ["PDPL Law, Article 12"]

    [item] = [item for item in views.report(state)["items"] if item["title"] == action["title"]]
    assert item["law"] == [] and item["law_note"] == w.NO_ARTICLE_FROM_THE_SCAN


# ---------------------------------------------------------------------------
# The law beside each item
# ---------------------------------------------------------------------------

def test_the_law_is_the_articles_the_judge_kept_in_agent_5s_order(finished):
    actions = {action["title"]: action for action in finished["action_plan"]}
    dropped = {article["display"] for finding in finished["findings"] for article in finding["articles_dropped"]}
    kept = {article["display"] for finding in finished["findings"] for article in finding["articles"]}
    for item in views.report(finished)["items"]:
        citations = [law["citation"] for law in item["law"]]
        if item["status"] != views.MET:
            assert citations == actions[item["title"]]["articles"]     # every one Agent 5 lists, in its order
        assert set(citations) <= kept                                   # and none the Judge only dropped
        assert not set(citations) & (dropped - kept)
        assert all(law["text"].strip() for law in item["law"])


def test_a_retrieved_paragraph_keeps_the_sentence_it_hangs_from():
    state = load("broken_shop")
    [item] = [item for item in views.report(state)["items"] if item["title"] == advice.TITLES["notice_at_collection"]]
    [law13] = [law for law in item["law"] if law["citation"] == "PDPL Law, Article 13(1)"]

    assert law13["lead_in"].startswith("When collecting Personal Data directly from the Data Subject")
    assert law13["text"] == "The legal basis for collecting their Personal Data."
    assert law13["why"]                                                  # the Judge's reason for keeping it


def test_a_paragraph_a_rule_cites_is_shown_on_its_own_under_the_articles_opening():
    """The purpose-beyond-basis rule cites LAW 6(2) by lookup, which carries all of Article 6. The page shows the
    ground the founder claimed, as the design does, under the sentence that makes it an exception."""
    state = load("broken_shop")
    [fix] = [item for item in views.report(state)["items"] if item["status"] == views.FIX]
    [law] = fix["law"]

    assert law["citation"] == "PDPL Law, Article 6, Paragraph 2"
    assert law["lead_in"] == get_article("LAW", 6).split("\n")[0]
    assert law["text"] == ("If the Processing is pursuant to another law or in implementation of a previous agreement "
                           "to which the Data Subject is a party.")


def test_an_article_cited_whole_is_shown_whole():
    state = load("clean_shop")
    [met] = [item for item in views.report(state)["items"] if item["status"] == views.MET]
    [law] = met["law"]

    assert law["citation"] == "PDPL Law, Article 29" and law["text"] == get_article("LAW", 29)


def test_a_paragraph_the_article_does_not_have_leaves_the_text_whole():
    assert views._paragraph_of("Opening:\n1- One.\n2- Two.\na) Two's item.", 2) == ("Opening:", "Two.\na) Two's item.")
    assert views._paragraph_of("Opening:\n1- One.", 5) is None


# ---------------------------------------------------------------------------
# What was found met, and what could not be judged
# ---------------------------------------------------------------------------

def test_a_duty_agent_4_found_met_is_listed_with_what_it_rests_on():
    state = load("clean_shop")
    shown = views.report(state)
    [met] = [item for item in shown["items"] if item["status"] == views.MET]
    [finding] = [finding for finding in state["findings"] if finding["verdict"] == "satisfied"]

    assert shown["counts"] == {"fix": 0, "confirm": len(state["action_plan"]), "met": 1}
    assert finding["finding_ref"] == "cross-border transfer" and met["title"] == "Your data stays in Saudi Arabia, in Dammam"
    assert met["explanation"] == [finding["summary"]] and met["severity"] is None and met["number"] is None
    assert met["where"] == [f"{pointer['source']}:{pointer['line']}" for pointer in finding["evidence"]]


# ---------------------------------------------------------------------------
# A met duty's title: plain words, never our name for the point
# ---------------------------------------------------------------------------

def cross_border(state: dict) -> dict:
    return next(finding for finding in state["findings"] if finding.get("rule") == jw.RULE_REGIONS_IN_KINGDOM)


def in_kingdom_hints(state: dict) -> list[dict]:
    return [state["storage_hints"][pointer["index"]] for pointer in cross_border(state)["evidence"]]


def test_the_cross_border_duty_names_no_city_when_the_regions_give_none():
    state = load("clean_shop")
    for hint in in_kingdom_hints(state):
        for fact in hint["regions"]:
            fact["detail"] = None
    assert views.met_title(cross_border(state), state) == "Your data stays in Saudi Arabia"


def test_the_cross_border_duty_names_every_city_the_regions_give():
    state = load("clean_shop")
    in_kingdom_hints(state)[-1]["regions"].append({"region": "me-central-1", "provider": "aws", "status": "in_kingdom",
                                                   "detail": "Riyadh"})
    assert views.met_title(cross_border(state), state) == "Your data stays in Saudi Arabia, in Dammam and Riyadh"


def test_a_service_the_founder_sends_no_personal_data_is_named_by_its_company():
    """The vendor rule (rules.point_rule): no saved run has it, so broken_shop's Mixpanel point is given
    the finding that rule makes."""
    state = load("broken_shop")
    finding = next(finding for finding in state["findings"] if finding["finding_ref"].startswith("mixpanel"))
    finding.update(verdict="satisfied", rule=jw.RULE_VENDOR_NO_PERSONAL_DATA, basis="rule")
    assert views.met_title(finding, state) == "You send Mixpanel no personal data"


def test_a_legal_basis_the_model_found_met_names_the_ground_the_founder_gave():
    state = load("flask_realworld")
    [finding] = [finding for finding in state["findings"] if finding["verdict"] == "satisfied"]
    assert finding["finding_ref"] == "legal basis answered: contract_or_law"
    assert views.met_title(finding, state) == "Your legal basis, a contract or another law, is one the Law recognises"


def test_a_duty_the_model_found_met_on_a_field_is_titled_by_the_duty_its_articles_state():
    state = json.loads((RUNS / "after" / "clean_shop" / "2.json").read_text(encoding="utf-8"))
    finding = next(finding for finding in state["findings"] if finding["finding_ref"] == "email at models/user.py:12")
    assert finding["verdict"] == "satisfied"
    assert views.met_title(finding, state) == w.MET_TITLES[jw.RETENTION_PRACTICE]


def test_every_way_a_finding_can_come_back_satisfied_has_a_plain_title():
    """Two rules can issue satisfied, and the model may find any duty met, so every duty has a title, and so does a
    finding with none. A new satisfied path in rules.py changes the count below and fails here until it has one."""
    assert set(w.MET_TITLES) == {jw.RULE_REGIONS_IN_KINGDOM, jw.RULE_VENDOR_NO_PERSONAL_DATA, *jw.KIND_PRIORITY, ""}
    source = Path(rules.__file__).read_text(encoding="utf-8")
    assert source.count("w.SATISFIED") == 3        # severity's check, the vendor rule, the cross-border finding


def test_no_saved_runs_met_duty_is_titled_by_its_internal_name():
    titles = set(w.MET_TITLES.values()) | {w.MET_NO_DATA_TO_A_SERVICE}
    seen = 0
    for path in sorted(RUNS.rglob("*.json")):
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or "findings" not in state:
            continue
        for finding in state["findings"]:
            if finding["verdict"] == "satisfied":
                title = views.met_title(finding, state)
                seen += 1
                assert title != finding["finding_ref"], path
                assert title in titles or title.startswith(("Your data stays in Saudi Arabia, in ",
                                                            "Your legal basis, ")), (path, title)
    assert seen >= 26


def test_no_point_left_unjudged_says_nothing_and_one_that_was_says_so_as_our_failure():
    state = load("broken_shop")
    assert views.report(state)["not_judged"] is None

    state["judge_status"]["points"][state["findings"][0]["finding_ref"]] = "failed"
    said = views.report(state)["not_judged"]
    assert said["points"] == [state["findings"][0]["finding_ref"]]
    assert said["sentence"].startswith("One point could not be judged, which is our failure")


def test_the_report_leaves_the_state_as_it_was(finished):
    before = json.dumps(finished, sort_keys=True)
    views.report(finished)
    assert json.dumps(finished, sort_keys=True) == before


# ---------------------------------------------------------------------------
# The questions and the answers
# ---------------------------------------------------------------------------

def test_the_questions_read_as_display_py_shows_them_with_every_option():
    state = load("broken_shop")
    shown = views.questions(state)

    assert [question["text"] for question in shown] == [item["text"] for item in display.shown(state)]
    for question, asked in zip(shown, state["questions"]):
        assert question["id"] == asked["id"] and question["why"] == asked["why_asked"]["reason"]
        assert question["parts"] == [{"id": part["id"], "prompt": part["prompt"], "type": part["type"],
                                      "options": part["options"]} for part in asked["parts"]]
        assert question["title"] == w.QUESTION_TITLES[asked["id"]]


def test_a_question_resting_on_places_shown_earlier_points_back_to_them():
    """broken_shop's purpose, basis and retention rest on exactly the four fields the consent question listed."""
    shown = {question["id"]: question for question in views.questions(load("broken_shop"))}

    assert shown["processing_basics"]["same_places_as"] == shown["consent_mechanism"]["number"]
    assert "the four fields listed above" in shown["processing_basics"]["text"]
    assert shown["processing_basics"]["places_line"] == "the same places as question 2"


def test_each_answer_reads_as_the_founder_gave_it():
    state = load("broken_shop")
    rows = {(row["question"], row["prompt"]): row["answer"] for row in views.answers(state)}
    by_part = {(number, part["part_id"]): part for number, answer in enumerate(state["answers"], start=1)
               for part in answer["parts"]}
    questions = {number: question for number, question in enumerate(state["questions"], start=1)}

    for (number, part_id), given in by_part.items():
        part = next(part for part in questions[number]["parts"] if part["id"] == part_id)
        said = rows[(number, part["prompt"])]
        if given["status"] != "answered":
            assert said == w.NOT_ANSWERED
        elif part["type"] == "text":
            assert said == f"“{given['text']}”"
        else:
            label = next(option["label"] for option in part["options"] if option["value"] == given["choice"])
            assert said == (f"{label} (you said: “{given['text']}”)" if given["text"] else label)



@pytest.mark.parametrize("spent, says", [(None, "which is our failure"),
                                         (w.NO_CREDIT, "ran out of credit while the Judge was working"),
                                         (w.SPEND_LIMIT, "reached its spending limit while the Judge was working")])
def test_the_points_not_judged_say_why_when_the_job_knows(spent, says):
    """Only the live page can know why the Judge's calls stopped being paid for: the state doesn't record it."""
    state = load("broken_shop")
    state["judge_status"] = copy.deepcopy(state["judge_status"])
    for finding in state["findings"][:2]:
        state["judge_status"]["points"][finding["finding_ref"]] = "failed"

    sentence = views.report(state, spent=spent)["not_judged"]["sentence"]

    assert sentence.startswith("2 points could not be judged") and says in sentence
    assert "nothing about them is" in sentence.lower()


def test_one_point_not_judged_is_an_it_and_not_a_them():
    state = load("broken_shop")
    state["judge_status"] = copy.deepcopy(state["judge_status"])
    state["judge_status"]["points"][state["findings"][0]["finding_ref"]] = "failed"

    for spent in (None, w.NO_CREDIT, w.SPEND_LIMIT):
        sentence = views.report(state, spent=spent)["not_judged"]["sentence"]
        assert sentence.startswith("One point could not be judged") and "nothing about it is" in sentence.lower()
