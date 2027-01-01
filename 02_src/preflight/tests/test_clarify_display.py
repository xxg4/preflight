"""Tests for clarify/display.py: what a founder reads for each of Agent 2's questions.

Presentation only. These tests read what the terminal and the demo page show, and check that the saved state never
changes: a back-reference replaces what a founder would read twice, never a word or a pointer Agents 3 to 5 read.
Expected text is copied by hand from EXPECTED_QUESTIONS.md and the wording.
"""

import copy

from clarify_helpers import AUTH_TEXT_TAIL, PROCESSING_TEXT_TAIL, agent_1_state, endpoint, field, scanned
from helpers import BROKEN_SHOP, CLEAN_SHOP_JS

from clarify import agent, display

BROKEN_SHOP_FIELDS = ["models/user.py:10", "models/user.py:11", "models/user.py:12", "models/user.py:13"]


def shown(state):
    """What the founder reads for each asked question, by question id."""
    return {item["question"]["id"]: item for item in display.shown(agent.generate_questions(state))}


def test_a_question_resting_on_places_already_listed_points_back_instead_of_listing_them_again():
    """broken_shop's consent and processing questions rest on the same four fields."""
    items = shown(scanned(BROKEN_SHOP))

    consent, basics = items["consent_mechanism"], items["processing_basics"]
    assert consent["text"].startswith("We couldn't find consent code in this repo, and your app stores email "
                                      "(models/user.py:10), phone (models/user.py:11), national_id (models/user.py:12) "
                                      "and date_of_birth (models/user.py:13).")
    assert (consent["places"], consent["places_shown_in"]) == (BROKEN_SHOP_FIELDS, None)
    assert display.places_line(consent) == ", ".join(BROKEN_SHOP_FIELDS)
    assert basics["text"] == "Your app stores the four fields listed above." + PROCESSING_TEXT_TAIL
    assert (basics["places"], basics["places_shown_in"]) == (BROKEN_SHOP_FIELDS, 2)
    assert display.places_line(basics) == "the same places as question 2"


def test_only_what_a_founder_reads_changes_and_the_saved_state_keeps_every_word_and_pointer():
    state = agent.generate_questions(scanned(BROKEN_SHOP))
    before = copy.deepcopy(state)

    items = display.shown(state)

    assert state == before
    assert [item["question"] for item in items] == state["questions"]
    assert [item["text"] for item in items[:4]] == [question["text"] for question in state["questions"][:4]]
    assert [item["places_shown_in"] for item in items] == [None, None, None, None, 2]


def test_one_field_already_listed_is_the_field_listed_above():
    items = shown(agent_1_state(fields=[field("email", "models/user.py", 7)]))

    assert items["processing_basics"]["text"] == "Your app stores the field listed above." + PROCESSING_TEXT_TAIL
    assert display.places_line(items["processing_basics"]) == "the same place as question 1"


def test_more_than_ten_fields_are_counted_in_digits():
    items = shown(agent_1_state(fields=[field(f"note_{number}", "models/user.py", number) for number in range(1, 13)]))

    assert items["consent_mechanism"]["text"].startswith("We couldn't find consent code in this repo, and your app "
                                                         "stores note_1 (models/user.py:1), note_2 (models/user.py:2), "
                                                         "note_3 (models/user.py:3), note_4 (models/user.py:4), note_5 "
                                                         "(models/user.py:5) and 7 more.")
    assert items["processing_basics"]["text"] == "Your app stores the 12 fields listed above." + PROCESSING_TEXT_TAIL


def test_a_route_already_listed_is_the_route_listed_above():
    """With no stored fields, the routes that take data are what the questions cite."""
    items = shown(agent_1_state(endpoints=[endpoint("POST /api/signup", "app/routes.py", 23, fields=["email"])]))

    assert items["consent_mechanism"]["text"].startswith(
        "We couldn't find consent code in this repo, and your app takes data at POST /api/signup (app/routes.py:23).")
    assert items["endpoint_auth"]["text"] == ("These routes accept data, and we couldn't see a sign-in check on them: "
                                             "the route listed above." + AUTH_TEXT_TAIL)
    assert items["processing_basics"]["text"] == "Your app takes data at the route listed above." + PROCESSING_TEXT_TAIL


def test_routes_already_listed_are_counted_like_fields():
    items = shown(agent_1_state(endpoints=[endpoint("POST /api/signup", "app/routes.py", 23, fields=["email"]),
                                           endpoint("POST /api/orders", "app/routes.py", 40, fields=["address"])]))

    assert items["processing_basics"]["text"] == ("Your app takes data at the two routes listed above."
                                                  + PROCESSING_TEXT_TAIL)
    assert display.places_line(items["processing_basics"]) == "the same places as question 1"


def test_questions_resting_on_different_places_list_their_own():
    """clean_shop_js's consent question cites the prompt and the check, and its processing question the prompt."""
    items = shown(scanned(CLEAN_SHOP_JS))

    assert [item["places_shown_in"] for item in items.values()] == [None, None]
    assert items["processing_basics"]["text"].startswith("Your form at components/SignupForm.tsx:6 asks people for "
                                                         "consent.")


def test_a_question_citing_a_place_already_shown_points_back_to_it_and_keeps_its_own_words():
    """The national ID question cites the route's line, and the consent question rests on that same route."""
    items = shown(agent_1_state(endpoints=[endpoint("POST /api/signup", "app/routes.py", 23, fields=["nationalId"])]))

    consent = items["consent_mechanism"]
    assert consent["places_shown_in"] == 1
    assert display.places_line(consent) == "the same place as question 1"
    assert "your app takes data at POST /api/signup (app/routes.py:23)." in consent["text"]  # listed here first
