"""Tests for clarify/terminal.py: asking Agent 2's questions in a terminal and collecting the answers.

A stand-in for the founder types scripted lines and records every prompt and line shown, so these tests read exactly
what a person would see. Expected text is copied by hand from EXPECTED_QUESTIONS.md and the wording.
"""

from clarify_helpers import FOUNDER, FOUNDER_ANSWERS, FOUNDER_TYPES, agent_1_state, field, scanned
from helpers import BROKEN_SHOP, CLEAN_SHOP

from clarify import agent, terminal

SKIP = "press Enter to skip"
INTRO_FIVE = ("There are 5 questions. Answer what you can, and press Enter to skip any part you can't: a skipped part is "
              "recorded as unanswered, never guessed.")


class Person:
    """Stands in for a founder at a terminal: types the given lines in order, and sees every prompt and line."""

    def __init__(self, typed):
        self.typed, self.prompts, self.shown = list(typed), [], []

    def read(self, prompt):
        self.prompts.append(prompt)
        if not self.typed:
            raise EOFError
        return self.typed.pop(0)

    def write(self, line):
        self.shown.append(line)


def asked(state, start=0, stop=None):
    """The state, asking only its questions from start to stop."""
    return dict(state, questions=state["questions"][start:stop])


def fixture(path, start=0, stop=None):
    """A fixture's state with Agent 2's questions, asking only those from start to stop."""
    return asked(agent.generate_questions(scanned(path)), start, stop)


def test_a_question_shows_its_words_why_it_s_asked_and_where_in_the_code_it_came_from():
    person = Person(["6"])

    terminal.ask(fixture(BROKEN_SHOP, stop=1), person.read, person.write)

    assert person.shown == [
        "There is 1 question. Answer what you can, and press Enter to skip any part you can't: a skipped part is "
        "recorded as unanswered, never guessed.",
        "",
        "Question 1 of 1",
        "You collect national ID or Iqama numbers at models/user.py:12 and app/routes.py:19. Do you verify them with "
        "Nafath, Yakeen, Absher or a KYC provider?",
        "Why we ask: The scan can't see identity checks made through Nafath, Yakeen, Absher or a KYC provider: none "
        "publishes a package or host to look for.",
        "Found in your code at: models/user.py:12, app/routes.py:19",
        "  1. Nafath", "  2. Yakeen", "  3. Absher", "  4. A KYC provider", "  5. Another way",
        "  6. We don't verify them",
    ]
    assert person.prompts == [f"Choose 1-6, or {SKIP}: "]


def test_a_question_resting_on_places_already_listed_points_back_instead_of_repeating_them():
    """broken_shop's questions 2 and 5 rest on the same four fields."""
    person = Person(FOUNDER_TYPES)

    terminal.ask(fixture(BROKEN_SHOP), person.read, person.write)

    fifth = person.shown.index("Question 5 of 5")
    assert person.shown[fifth + 1:fifth + 4] == [
        "Your app stores the four fields listed above. Code can't show what this data is used for, the legal basis for "
        "processing it, or how long it's kept.",
        "Why we ask: No code can show these, so the scan always leaves them to you.",
        "Found in your code at: the same places as question 2",
    ]
    assert ("Found in your code at: models/user.py:10, models/user.py:11, models/user.py:12, models/user.py:13"
            in person.shown)  # question 2 still lists them


def test_brief_shows_each_question_and_its_options_without_why_or_where():
    person = Person(["6"])

    terminal.ask(fixture(BROKEN_SHOP, stop=1), person.read, person.write, brief=True)

    assert person.shown == [
        "There is 1 question. Answer what you can, and press Enter to skip any part you can't: a skipped part is "
        "recorded as unanswered, never guessed.",
        "",
        "Question 1 of 1",
        "You collect national ID or Iqama numbers at models/user.py:12 and app/routes.py:19. Do you verify them with "
        "Nafath, Yakeen, Absher or a KYC provider?",
        "  1. Nafath", "  2. Yakeen", "  3. Absher", "  4. A KYC provider", "  5. Another way",
        "  6. We don't verify them",
    ]


def test_a_number_picks_its_option():
    person = Person(["6"])

    assert terminal.ask(fixture(BROKEN_SHOP, stop=1), person.read, person.write) == {
        "national_id_verification": {"answer": {"choice": "not_verified"}}}


def test_an_option_with_a_detail_asks_for_its_words_and_one_without_doesnt():
    person = Person(["4", "Elm, through a reseller"])

    answers = terminal.ask(fixture(BROKEN_SHOP, stop=1), person.read, person.write)

    assert answers == {"national_id_verification": {"answer": {"choice": "kyc_provider", "text": "Elm, through a reseller"}}}
    assert person.prompts == [f"Choose 1-6, or {SKIP}: ", f"Which provider? ({SKIP}): "]


def test_an_empty_line_skips_a_part_and_the_part_is_left_to_be_recorded_unanswered():
    person = Person(["", ""])

    answers = terminal.ask(fixture(CLEAN_SHOP, stop=1), person.read, person.write)

    assert answers == {}
    assert person.prompts == [f"Choose 1-3, or {SKIP}: "]


def test_a_choice_that_isnt_on_the_list_is_asked_for_again():
    person = Person(["7", "yes", "²", "0", "6"])

    answers = terminal.ask(fixture(BROKEN_SHOP, stop=1), person.read, person.write)

    assert answers == {"national_id_verification": {"answer": {"choice": "not_verified"}}}
    assert person.shown.count("Choose a number from 1 to 6, or press Enter to skip.") == 4
    assert len(person.prompts) == 5


def test_an_arabic_indic_digit_picks_its_option():
    person = Person(["٦"])

    assert terminal.ask(fixture(BROKEN_SHOP, stop=1), person.read, person.write) == {
        "national_id_verification": {"answer": {"choice": "not_verified"}}}


def test_a_question_with_several_parts_numbers_them_and_a_text_part_takes_words():
    person = Person(["Accounts and order updates", "2", ""])

    answers = terminal.ask(fixture(CLEAN_SHOP, start=1), person.read, person.write)

    assert answers == {"processing_basics": {"purpose_of_processing": {"text": "Accounts and order updates"},
                                             "legal_basis": {"choice": "contract_or_law"}}}
    assert "Part 1 of 3: What is it used for? Name each use." in person.shown
    assert "Part 3 of 3: How long do you keep it?" in person.shown
    assert person.prompts == [f"Your answer ({SKIP}): ", f"Choose 1-7, or {SKIP}: ", f"Choose 1-4, or {SKIP}: "]


def test_a_part_about_one_item_is_headed_by_that_item():
    person = Person(["1"])

    terminal.ask(fixture(CLEAN_SHOP, stop=1), person.read, person.write)

    assert person.shown[-4:] == ["POST /api/signup (app/routes.py:23)", "  1. Open by design",
                                 "  2. Signed-in users only, checked where the scan couldn't see",
                                 "  3. Should be signed-in users only, but it isn't checked yet"]


def test_input_that_ends_early_leaves_the_rest_unanswered_and_says_so():
    person = Person(["6", "3"])

    answers = terminal.ask(fixture(BROKEN_SHOP), person.read, person.write)

    assert answers == {"national_id_verification": {"answer": {"choice": "not_verified"}},
                       "consent_mechanism": {"ui_prompt": {"choice": "not_yet"}}}
    assert person.shown[-1] == "Input ended, so every part not answered yet is recorded as unanswered."


def test_a_secret_shaped_place_is_shown_masked():
    state = agent.generate_questions(agent_1_state(fields=[field("national_id", "src/lib/aB3dE5fG7hJ9kL2mN4pQ6rS8tU0vW1xY3z.py", 3)]))
    person = Person([])

    terminal.ask(asked(state, stop=1), person.read, person.write)

    assert "Found in your code at: [REDACTED].py:3" in person.shown


def test_the_same_place_twice_is_shown_once():
    state = agent.generate_questions(agent_1_state(fields=[field("national_id", "db/tables.py", 7),
                                                           field("iqama_number", "db/tables.py", 7)]))
    person = Person([])

    terminal.ask(asked(state, stop=1), person.read, person.write)

    assert "Found in your code at: db/tables.py:7" in person.shown


def test_no_questions_says_so():
    person = Person([])

    assert terminal.ask(agent.generate_questions(agent_1_state()), person.read, person.write) == {}
    assert person.shown == ["There are no questions to ask."]


def test_what_the_founder_types_becomes_what_process_answers_takes():
    """The whole of broken_shop at the terminal, as EXPECTED_QUESTIONS.md's end-to-end run answers it."""
    state = agent.generate_questions(scanned(BROKEN_SHOP))
    person = Person(FOUNDER_TYPES)

    answers = terminal.ask(state, person.read, person.write)

    assert answers == FOUNDER
    assert agent.process_answers(state, answers)["answers"] == FOUNDER_ANSWERS
    assert person.shown[0] == INTRO_FIVE
    assert person.typed == []  # every typed line was read
