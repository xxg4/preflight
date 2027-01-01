"""Tests for clarify/agent.py: generate_questions(state), its five tools, and the tracing guard it shares with Agent 1.

Expected questions are copied by hand from EXPECTED_QUESTIONS.md. The tracing tests follow test_agent.py's: every tool
refuses before LangChain starts its run, however it's called, and a fresh Python with tracing preset on is tested in
both orders, with uploads pointed at a closed local port so nothing can leave the machine.
"""

import ast
import asyncio
import copy
import inspect
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from clarify_helpers import (
    AGENT_1_KEYS, ANSWER_PART, AUTH_REASON, AUTH_TEXT_TAIL, CONSENT_BLIND_SPOT, CONSENT_NOT_FOUND, FOUNDER,
    FOUNDER_ANSWERS, NATIONAL_ID_REASON, PROCESSING_PARTS, PROCESSING_REASON, PROCESSING_TEXT_TAIL, QUESTION_IDS, ROUTE,
    SERVER_CHECK_PART, STORAGE_PART, UI_PROMPT_PART, VENDOR, VENDOR_REASON, agent_1_state, field, part, pointer, scanned,
)
from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS
from scanner import agent as scanner_agent

from clarify import agent, triggers

from langchain_core.callbacks import BaseCallbackHandler  # noqa: E402 - imported after the tracing guard is in place
from langchain_core.tools import StructuredTool, tool  # noqa: E402

PREFLIGHT = str(Path(agent.__file__).resolve().parent.parent)
BROKEN_SHOP_FIELDS = [pointer("personal_data_fields", 0, "models/user.py", 10),
                      pointer("personal_data_fields", 1, "models/user.py", 11),
                      pointer("personal_data_fields", 2, "models/user.py", 12),
                      pointer("personal_data_fields", 3, "models/user.py", 13)]
BROKEN_SHOP_ROUTE = pointer("collection_endpoints", 0, "app/routes.py", 19)
MIXPANEL = pointer("third_party_sdks", 0, "requirements.txt", 4)
CLEAN_SHOP_ROUTE = pointer("collection_endpoints", 0, "app/routes.py", 23)
CLEAN_SHOP_JS_PROMPT = pointer("consent_signals.evidence", 3, "components/SignupForm.tsx", 6)
CLEAN_SHOP_JS_CHECK = pointer("consent_signals.evidence", 0, "app/api/signup/route.ts", 8)
STORED_DATA = ("Your app stores email (models/user.py:10), phone (models/user.py:11), national_id (models/user.py:12) "
               "and date_of_birth (models/user.py:13).")


# ---------------------------------------------------------------------------
# The answer key: EXPECTED_QUESTIONS.md, fixture by fixture
# ---------------------------------------------------------------------------

def test_broken_shop_gets_the_answer_key_s_five_questions_all_asked():
    result = agent.generate_questions(scanned(BROKEN_SHOP))

    assert result["questions"] == [
        {"id": "national_id_verification",
         "text": ("You collect national ID or Iqama numbers at models/user.py:12 and app/routes.py:19. "
                  "Do you verify them with Nafath, Yakeen, Absher or a KYC provider?"),
         "why_asked": {"reason": NATIONAL_ID_REASON,
                       "evidence": [pointer("personal_data_fields", 2, "models/user.py", 12), BROKEN_SHOP_ROUTE]},
         "parts": [ANSWER_PART]},
        {"id": "consent_mechanism",
         "text": ("We couldn't find consent code in this repo, and your app stores email (models/user.py:10), "
                  "phone (models/user.py:11), national_id (models/user.py:12) and date_of_birth (models/user.py:13). "
                  "Where are people asked for consent, where is that consent checked on the server, and where is the "
                  "record stored?"),
         "why_asked": {"reason": CONSENT_NOT_FOUND, "evidence": BROKEN_SHOP_FIELDS},
         "parts": [UI_PROMPT_PART, SERVER_CHECK_PART, STORAGE_PART]},
        {"id": "endpoint_auth",
         "text": ("These routes accept data, and we couldn't see a sign-in check on them: POST /api/v1/signup "
                  "(app/routes.py:19)." + AUTH_TEXT_TAIL),
         "why_asked": {"reason": AUTH_REASON, "evidence": [BROKEN_SHOP_ROUTE]},
         "parts": [part("item_1", "POST /api/v1/signup (app/routes.py:19)", ROUTE, about=BROKEN_SHOP_ROUTE)]},
        {"id": "vendor_data_location",
         "text": ("Your app uses these third-party services, and we couldn't see where they keep the data it sends "
                  "them: mixpanel (requirements.txt:4). Where does each of them keep that data?"),
         "why_asked": {"reason": VENDOR_REASON, "evidence": [MIXPANEL]},
         "parts": [part("item_1", "mixpanel (requirements.txt:4)", VENDOR, about=MIXPANEL)]},
        {"id": "processing_basics",
         "text": STORED_DATA + PROCESSING_TEXT_TAIL,
         "why_asked": {"reason": PROCESSING_REASON, "evidence": BROKEN_SHOP_FIELDS},
         "parts": PROCESSING_PARTS},
    ]
    assert result["question_status"] == {"national_id_verification": "asked", "consent_mechanism": "asked",
                                          "endpoint_auth": "asked", "vendor_data_location": "asked",
                                          "processing_basics": "asked"}


def test_clean_shop_gets_two_questions_and_nothing_its_evidence_doesnt_warrant():
    result = agent.generate_questions(scanned(CLEAN_SHOP))

    assert result["questions"] == [
        {"id": "endpoint_auth",
         "text": ("These routes accept data, and we couldn't see a sign-in check on them: POST /api/signup "
                  "(app/routes.py:23)." + AUTH_TEXT_TAIL),
         "why_asked": {"reason": AUTH_REASON, "evidence": [CLEAN_SHOP_ROUTE]},
         "parts": [part("item_1", "POST /api/signup (app/routes.py:23)", ROUTE, about=CLEAN_SHOP_ROUTE)]},
        {"id": "processing_basics",
         "text": "Your app stores email (models/user.py:12)." + PROCESSING_TEXT_TAIL,
         "why_asked": {"reason": PROCESSING_REASON,
                       "evidence": [pointer("personal_data_fields", 0, "models/user.py", 12)]},
         "parts": PROCESSING_PARTS},
    ]
    assert result["question_status"] == {"national_id_verification": "not_triggered",
                                          "consent_mechanism": "not_triggered", "endpoint_auth": "asked",
                                          "vendor_data_location": "not_triggered", "processing_basics": "asked"}


def test_clean_shop_js_gets_two_questions_and_nothing_its_evidence_doesnt_warrant():
    result = agent.generate_questions(scanned(CLEAN_SHOP_JS))

    assert result["questions"] == [
        {"id": "consent_mechanism",
         "text": ("Your code asks for consent at components/SignupForm.tsx:6 and checks it on the server at "
                  "app/api/signup/route.ts:8. Where is the record stored?"),
         "why_asked": {"reason": CONSENT_BLIND_SPOT, "evidence": [CLEAN_SHOP_JS_PROMPT, CLEAN_SHOP_JS_CHECK]},
         "parts": [STORAGE_PART]},
        {"id": "processing_basics",
         "text": ("Your form at components/SignupForm.tsx:6 asks people for consent. Code can't show what the form's "
                  "data is used for, the legal basis for processing it, or how long it's kept."),
         "why_asked": {"reason": PROCESSING_REASON, "evidence": [CLEAN_SHOP_JS_PROMPT]},
         "parts": PROCESSING_PARTS},
    ]
    assert result["question_status"] == {"national_id_verification": "not_triggered", "consent_mechanism": "asked",
                                          "endpoint_auth": "not_triggered", "vendor_data_location": "not_triggered",
                                          "processing_basics": "asked"}


def test_every_clean_fixture_question_offers_the_answer_a_compliant_founder_gives():
    """A question with no answer that settles it for a compliant founder reads as an accusation (EXPECTED_QUESTIONS.md,
    the clean_shop gate)."""
    settling = {"endpoint_auth": {"item_1": "open_by_design"}, "consent_mechanism": {"storage": "in_code"},
                "processing_basics": {"legal_basis": "consent", "retention_period": "fixed_period"}}

    for fixture in (CLEAN_SHOP, CLEAN_SHOP_JS):
        for question in agent.generate_questions(scanned(fixture))["questions"]:
            for part_id, value in settling[question["id"]].items():
                options = next(item["options"] for item in question["parts"] if item["id"] == part_id)
                assert value in [option["value"] for option in options], (fixture.name, question["id"], part_id)


# ---------------------------------------------------------------------------
# Append-only, and what generate_questions refuses
# ---------------------------------------------------------------------------

def test_agent_1_s_nine_keys_come_back_exactly_as_they_went_in():
    state = scanned(BROKEN_SHOP)
    before = copy.deepcopy(state)

    result = agent.generate_questions(state)

    assert list(result) == [*AGENT_1_KEYS, "questions", "question_status"]
    assert {key: result[key] for key in AGENT_1_KEYS} == before
    assert state == before  # the state passed in isn't changed either


def test_a_state_that_already_has_questions_is_refused():
    once = agent.generate_questions(scanned(CLEAN_SHOP))

    with pytest.raises(ValueError, match="already has questions"):
        agent.generate_questions(once)


@pytest.mark.parametrize("missing", ["unknowns", "consent_signals", "storage_hints"])
def test_a_state_that_isnt_agent_1_s_is_refused(missing):
    state = scanned(CLEAN_SHOP)
    del state[missing]

    with pytest.raises(ValueError, match=f"not an Agent 1 state: it has no {missing}"):
        agent.generate_questions(state)


# ---------------------------------------------------------------------------
# The limit: up to four required questions, and processing_basics always
# ---------------------------------------------------------------------------

@tool
def find_fifth_question(personal_data_fields: list[dict[str, object]]) -> dict[str, object]:
    """A stand-in for a fifth required category, such as a coverage question from team decision A or C."""
    return {"status": "triggered", "question": {
        "id": "fifth_required", "text": "Which personal data does your app collect?",
        "why_asked": {"reason": "A fifth required category.",
                      "evidence": [pointer("personal_data_fields", 0, "models/user.py", 10)]},
        "parts": [part("answer", "", [], kind="text")],
    }}


def test_a_fifth_required_question_is_over_limit_while_processing_basics_is_still_asked(monkeypatch):
    fifth = ("find_fifth_question", "fifth_required", True, ("personal_data_fields",))
    monkeypatch.setattr(agent, "TOOL_PLAN", (*agent.TOOL_PLAN[:4], fifth, agent.TOOL_PLAN[4]))
    monkeypatch.setitem(agent.tool_registry, "find_fifth_question", find_fifth_question)

    result = agent.generate_questions(scanned(BROKEN_SHOP))

    assert [question["id"] for question in result["questions"]] == QUESTION_IDS
    assert result["question_status"] == {"national_id_verification": "asked", "consent_mechanism": "asked",
                                          "endpoint_auth": "asked", "vendor_data_location": "asked",
                                          "fifth_required": "over_limit", "processing_basics": "asked"}


# ---------------------------------------------------------------------------
# A broken question costs only itself
# ---------------------------------------------------------------------------

def test_a_tool_that_raises_costs_only_its_own_question(monkeypatch, caplog):
    def raises(*args, **kwargs):
        raise RuntimeError("a bug in the trigger")

    monkeypatch.setattr(triggers, "auth_question", raises)
    with caplog.at_level(logging.ERROR, logger="clarify.agent"):
        result = agent.generate_questions(scanned(BROKEN_SHOP))

    assert result["question_status"]["endpoint_auth"] == "failed"
    assert [question["id"] for question in result["questions"]] == [
        "national_id_verification", "consent_mechanism", "vendor_data_location", "processing_basics"]
    assert "endpoint_auth" in caplog.text and "a bug in the trigger" in caplog.text


@pytest.mark.parametrize("damage", [
    lambda question: question["why_asked"]["evidence"][0].update(line=99),  # the line moved
    lambda question: question["why_asked"]["evidence"][0].update(index=7),  # no such finding
    # A real finding, but in a list Agent 2 never cites: storage_hints[0] is .env.example:4
    lambda question: question["why_asked"]["evidence"][0].update(key="storage_hints", source=".env.example", line=4),
    lambda question: question["why_asked"]["evidence"][0].update(key="repo"),  # not a list of findings at all
    lambda question: question["parts"][0]["about"].update(source="elsewhere.txt"),  # a part's own pointer
])
def test_a_question_whose_pointer_doesnt_match_the_scan_fails(monkeypatch, caplog, damage):
    real = triggers.vendor_question

    def misplaced(*args):
        result = real(*args)
        damage(result["question"])
        return result

    monkeypatch.setattr(triggers, "vendor_question", misplaced)
    with caplog.at_level(logging.ERROR, logger="clarify.agent"):
        result = agent.generate_questions(scanned(BROKEN_SHOP))

    assert result["question_status"]["vendor_data_location"] == "failed"
    assert "vendor_data_location" not in [question["id"] for question in result["questions"]]
    assert "vendor_data_location" in caplog.text


def test_a_tool_s_error_is_logged_with_its_secrets_masked(monkeypatch, caplog):
    def raises(*args, **kwargs):
        raise RuntimeError("failed near key AKIAIOSFODNN7EXAMPLE")

    monkeypatch.setattr(triggers, "vendor_question", raises)
    with caplog.at_level(logging.ERROR, logger="clarify.agent"):
        agent.generate_questions(scanned(BROKEN_SHOP))

    assert "failed near key [REDACTED]" in caplog.text
    assert "AKIAIOSFODNN7EXAMPLE" not in caplog.text


def test_a_pointer_with_a_negative_index_fails_even_though_python_would_reach_the_finding(monkeypatch):
    real = triggers.national_id_question

    def negative(*args):
        result = real(*args)
        result["question"]["why_asked"]["evidence"][1]["index"] = -1  # one route in the list, so [-1] is its [0]
        return result

    monkeypatch.setattr(triggers, "national_id_question", negative)
    result = agent.generate_questions(scanned(BROKEN_SHOP))

    assert result["question_status"]["national_id_verification"] == "failed"


def test_a_question_not_shaped_as_the_contract_says_fails_alone(monkeypatch, caplog):
    monkeypatch.setattr(triggers, "vendor_question",
                        lambda *args: {"status": "triggered", "question": {"id": "vendor_data_location", "text": "?"}})

    with caplog.at_level(logging.ERROR, logger="clarify.agent"):
        result = agent.generate_questions(scanned(BROKEN_SHOP))

    assert result["question_status"]["vendor_data_location"] == "failed"
    assert [question["id"] for question in result["questions"]] == [
        "national_id_verification", "consent_mechanism", "endpoint_auth", "processing_basics"]
    assert "vendor_data_location" in caplog.text


def test_text_a_trigger_forgot_to_redact_fails_and_the_log_names_the_place_not_the_value(monkeypatch, caplog):
    secret = "aB3dE5fG7hJ9kL2mN4pQ6rS8tU0vW1xY3z"
    monkeypatch.setattr(triggers, "redact", lambda text: text)
    state = agent_1_state(fields=[field("national_id", f"src/lib/{secret}.py", 3)])

    with caplog.at_level(logging.ERROR, logger="clarify.agent"):
        result = agent.generate_questions(state)

    failed = {question_id for question_id, status in result["question_status"].items() if status == "failed"}
    assert failed == {"national_id_verification", "consent_mechanism", "processing_basics"}  # each quotes the path
    assert result["questions"] == []
    assert "national_id_verification" in caplog.text and "text" in caplog.text
    assert secret not in caplog.text


# ---------------------------------------------------------------------------
# The tool pattern, as in Agent 1
# ---------------------------------------------------------------------------

COURSE_DISPATCHER = """def tool_dispatcher(tool_name: str, **kwargs):
    \"\"\"Safe tool dispatcher with standardized response format.\"\"\"
    if tool_name not in tool_registry:
        return {'status': 'error', 'tool': tool_name, 'error': f'Tool "{tool_name}" not found'}
    try:
        tool = tool_registry[tool_name]
        result = tool.run(kwargs) if hasattr(tool, 'run') else tool(**kwargs)
        return {'status': 'success', 'tool': tool_name, 'result': result}
    except Exception as e:
        return {'status': 'error', 'tool': tool_name, 'error': str(e)}
"""

TOOL_NAMES = ["find_national_id_question", "find_consent_question", "find_auth_question", "find_vendor_question",
              "find_processing_question"]
TOOL_INPUT = {"collection_endpoints": []}


class RunStarts(BaseCallbackHandler):
    """Records each tool run LangChain starts. The LangSmith tracer is a callback like this one, added in the same step."""

    def __init__(self):
        self.started = []

    def on_tool_start(self, serialized, input_str, **kwargs):
        self.started.append(input_str)


def tool_input(name: str) -> dict:
    """Arguments each tool accepts, taken from an empty Agent 1 state."""
    state = agent_1_state()
    inputs = next(keys for tool_name, _, _, keys in agent.TOOL_PLAN if tool_name == name)
    return {key: state[key] for key in inputs}


def test_the_dispatcher_is_still_the_course_s_own():
    """Word for word, with the one approved difference: success instead of the notebook's seccuss."""
    assert inspect.getsource(agent.tool_dispatcher) == COURSE_DISPATCHER


def test_the_five_tools_are_registered_in_the_order_the_questions_are_asked():
    assert [name for name, _, _, _ in agent.TOOL_PLAN] == TOOL_NAMES
    assert [question_id for _, question_id, _, _ in agent.TOOL_PLAN] == QUESTION_IDS
    assert list(agent.tool_registry) == TOOL_NAMES


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_every_tool_refuses_before_langchain_starts_its_run(monkeypatch, name):
    monkeypatch.setattr(scanner_agent, "_tracing_v2_is_enabled", lambda: True)
    runs = RunStarts()

    with pytest.raises(scanner_agent.TracingIsOn, match=f"so running {name} would"):
        agent.tool_registry[name].run(tool_input(name), callbacks=[runs])

    assert runs.started == []  # a started run is one the tracer would have uploaded


@pytest.mark.parametrize("call", ["run", "arun", "invoke", "ainvoke", "batch", "stream"])
def test_a_tool_refuses_through_every_way_it_can_be_called(monkeypatch, call):
    monkeypatch.setattr(scanner_agent, "_tracing_v2_is_enabled", lambda: True)
    guarded = agent.find_auth_question
    calls = {
        "run": lambda: guarded.run(TOOL_INPUT),
        "arun": lambda: asyncio.run(guarded.arun(TOOL_INPUT)),
        "invoke": lambda: guarded.invoke(TOOL_INPUT),
        "ainvoke": lambda: asyncio.run(guarded.ainvoke(TOOL_INPUT)),
        "batch": lambda: guarded.batch([TOOL_INPUT]),
        "stream": lambda: list(guarded.stream(TOOL_INPUT)),
    }

    with pytest.raises(scanner_agent.TracingIsOn):
        calls[call]()


def test_through_the_dispatcher_a_refusal_is_an_error_status(monkeypatch):
    monkeypatch.setattr(scanner_agent, "_tracing_v2_is_enabled", lambda: True)

    dispatched = agent.tool_dispatcher("find_auth_question", **TOOL_INPUT)

    assert dispatched["status"] == "error"
    assert dispatched["error"].startswith("LangSmith tracing is on in this process, so running find_auth_question")


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_a_guarded_tool_is_the_tool_the_course_decorator_builds(name):
    """Same name, description and argument schema as a plain @tool, so a teammate's code sees no difference."""
    guarded, plain = agent.tool_registry[name], tool(agent.tool_registry[name].func)

    assert isinstance(guarded, StructuredTool)
    assert (guarded.name, guarded.description) == (plain.name, plain.description)
    assert guarded.args_schema.model_json_schema() == plain.args_schema.model_json_schema()


# ---------------------------------------------------------------------------
# Tracing already on
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("mode", [True, "local"])
def test_with_tracing_on_no_tool_runs_and_every_question_is_not_run(monkeypatch, caplog, mode):
    """LangSmith can answer "local", which is truthy; refusing is the safe reading of it."""
    dispatched = []
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: mode)
    monkeypatch.setattr(agent, "tool_dispatcher", lambda name, **kwargs: dispatched.append(name))

    with caplog.at_level(logging.ERROR, logger="clarify.agent"):
        result = agent.generate_questions(scanned(BROKEN_SHOP))

    assert dispatched == []
    assert result["questions"] == []
    assert result["question_status"] == dict.fromkeys(QUESTION_IDS, "not_run")
    assert "LangSmith tracing is on" in caplog.text


def test_agent_2_checks_tracing_with_the_function_agent_1_s_canary_pins():
    """Agent 1's canary fails loudly if langchain_core stops deciding tracing with this function. Agent 2 must use the
    same one, or that canary wouldn't cover it."""
    assert agent._tracing_v2_is_enabled is scanner_agent._tracing_v2_is_enabled


def python_with_tracing_on(script: str) -> list[str]:
    """Run a script in a fresh Python whose environment turns LangSmith tracing on, and return its printed lines."""
    # This process's guard set all four variables to false, and LangSmith reads the _V2 ones first, so they're removed
    # rather than inherited: otherwise tracing is never on in the child, and these tests pass for nothing.
    env = {name: value for name, value in os.environ.items() if name not in scanner_agent.TRACING_VARIABLES}
    env.update(LANGSMITH_TRACING="true", LANGSMITH_ENDPOINT="http://127.0.0.1:9",
               LANGSMITH_API_KEY="lsv2_pt_placeholder_not_a_key", PYTHONIOENCODING="utf-8")
    run = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, encoding="utf-8",
                         timeout=120)
    assert run.returncode == 0, run.stderr
    return run.stdout.split("\n")


def test_importing_agent_2_first_turns_tracing_off_before_any_langchain_code_runs():
    tracing_on_at_start, statuses = python_with_tracing_on(f"""
import os, sys
sys.path.insert(0, {PREFLIGHT!r})
print(os.environ["LANGSMITH_TRACING"] == "true")
from clarify import agent as clarify_agent
from scanner import agent
print(",".join(clarify_agent.generate_questions(agent.scan_repo({str(BROKEN_SHOP)!r}))["question_status"].values()))
""")[:2]

    assert tracing_on_at_start == "True"
    assert statuses == "asked,asked,asked,asked,asked"


def test_generate_questions_refuses_when_langchain_already_cached_tracing_on(tmp_path):
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps(scanned(BROKEN_SHOP), ensure_ascii=False), encoding="utf-8")

    tracing_on_at_start, outcome = python_with_tracing_on(f"""
import json, sys
sys.path.insert(0, {PREFLIGHT!r})
from langchain_core.tracers.context import _tracing_v2_is_enabled
print(_tracing_v2_is_enabled())
from clarify import agent as clarify_agent
with open({str(state_file)!r}, encoding="utf-8") as handle:
    result = clarify_agent.generate_questions(json.load(handle))
print(",".join(result["question_status"].values()), len(result["questions"]))
""")[:2]

    assert tracing_on_at_start == "True"
    assert outcome == "not_run,not_run,not_run,not_run,not_run 0"


def test_a_direct_tool_call_refuses_when_langchain_already_cached_tracing_on():
    tracing_on_at_start, outcome = python_with_tracing_on(f"""
import sys
sys.path.insert(0, {PREFLIGHT!r})
from langchain_core.tracers.context import _tracing_v2_is_enabled
print(_tracing_v2_is_enabled())
from clarify import agent as clarify_agent
from scanner.agent import TracingIsOn
try:
    clarify_agent.find_auth_question.invoke({{"collection_endpoints": []}})
    print("ran")
except TracingIsOn:
    print("refused")
""")[:2]

    assert tracing_on_at_start == "True"
    assert outcome == "refused"


# ---------------------------------------------------------------------------
# process_answers: the shape is checked, the content is taken as given
# ---------------------------------------------------------------------------

UNANSWERED = {"status": "unanswered", "choice": "", "text": ""}


def asked(fixture: Path) -> dict:
    return agent.generate_questions(scanned(fixture))


def test_every_asked_part_is_recorded_answered_or_unanswered():
    assert agent.process_answers(asked(BROKEN_SHOP), FOUNDER)["answers"] == FOUNDER_ANSWERS


def test_answering_adds_the_answers_and_changes_nothing_already_in_the_state():
    state = asked(BROKEN_SHOP)
    before = copy.deepcopy(state)

    result = agent.process_answers(state, FOUNDER)

    assert list(result) == [*AGENT_1_KEYS, "questions", "question_status", "answers"]
    assert {key: result[key] for key in before} == before
    assert state == before  # the state passed in isn't changed either


def test_no_answer_at_all_records_every_part_unanswered_rather_than_nothing():
    assert agent.process_answers(asked(CLEAN_SHOP), {})["answers"] == [
        {"question_id": "endpoint_auth", "parts": [{"part_id": "item_1", **UNANSWERED}]},
        {"question_id": "processing_basics", "parts": [{"part_id": "purpose_of_processing", **UNANSWERED},
                                                       {"part_id": "legal_basis", **UNANSWERED},
                                                       {"part_id": "retention_period", **UNANSWERED}]},
    ]


def test_any_answer_that_fits_is_taken_as_given():
    """Nothing judges an answer: "We're not sure", a one-word purpose, and words beside a choice that asked for none."""
    answers = {"processing_basics": {"purpose_of_processing": {"text": "  sales  "},
                                     "legal_basis": {"choice": "not_sure", "text": "our lawyer is checking"}}}

    parts = agent.process_answers(asked(CLEAN_SHOP), answers)["answers"][1]["parts"]

    assert parts[:2] == [
        {"part_id": "purpose_of_processing", "status": "answered", "choice": "", "text": "sales"},
        {"part_id": "legal_basis", "status": "answered", "choice": "not_sure", "text": "our lawyer is checking"},
    ]


def test_the_founder_s_words_pass_through_redact_as_they_re_recorded():
    answers = {"endpoint_auth": {"item_1": {"choice": "checked_elsewhere",
                                            "text": "at our gateway, key AKIAIOSFODNN7EXAMPLE"}}}

    part = agent.process_answers(asked(CLEAN_SHOP), answers)["answers"][0]["parts"][0]

    assert part == {"part_id": "item_1", "status": "answered", "choice": "checked_elsewhere",
                    "text": "at our gateway, key [REDACTED]"}


def test_words_of_only_spaces_leave_a_text_part_unanswered():
    answers = {"processing_basics": {"purpose_of_processing": {"text": "   "}}}

    part = agent.process_answers(asked(CLEAN_SHOP), answers)["answers"][1]["parts"][0]

    assert part == {"part_id": "purpose_of_processing", **UNANSWERED}


@pytest.mark.parametrize(("answers", "reason"), [
    (["open_by_design"], "answers must be keyed by question id"),
    ({"data_retention": {}}, "no question 'data_retention' was asked"),
    ({"endpoint_auth": "open_by_design"}, "endpoint_auth: its answers must be keyed by part id"),
    ({"endpoint_auth": {"item_2": {"choice": "open_by_design"}}}, "endpoint_auth has no part 'item_2'"),
    ({"endpoint_auth": {"item_1": "open_by_design"}}, "endpoint_auth.item_1: an answer holds only a choice and its words"),
    ({"endpoint_auth": {"item_1": {"choise": "open_by_design"}}},
     "endpoint_auth.item_1: an answer holds only a choice and its words"),
    ({"endpoint_auth": {"item_1": {"choice": 1}}}, "endpoint_auth.item_1: a choice and its words must be text"),
    ({"endpoint_auth": {"item_1": {"choice": "yes"}}},
     "endpoint_auth.item_1: that choice isn't one of the options the part offered"),
    ({"processing_basics": {"purpose_of_processing": {"choice": "consent"}}},
     "processing_basics.purpose_of_processing: a text part takes no choice"),
    ({"processing_basics": {"legal_basis": {"text": "consent, I think"}}},
     "processing_basics.legal_basis: words were given without a choice"),
    # One answer that fits beside one that doesn't: refused whole, so nothing is half-recorded.
    ({"endpoint_auth": {"item_1": {"choice": "open_by_design"}}, "processing_basics": {"legal_basis": {"choice": "maybe"}}},
     "processing_basics.legal_basis: that choice isn't one of the options the part offered"),
])
def test_an_answer_that_doesnt_fit_the_questions_is_refused_whole(answers, reason):
    state = asked(CLEAN_SHOP)
    before = copy.deepcopy(state)

    with pytest.raises(ValueError, match=re.escape(reason)):
        agent.process_answers(state, answers)
    assert state == before


def test_a_refused_answer_names_the_place_and_never_echoes_what_was_sent():
    with pytest.raises(ValueError) as refused:
        agent.process_answers(asked(CLEAN_SHOP), {"endpoint_auth": {"item_1": {"choice": "AKIAIOSFODNN7EXAMPLE"}}})

    assert "endpoint_auth.item_1" in str(refused.value) and "AKIAIOSFODNN7EXAMPLE" not in str(refused.value)


def test_answers_need_questions_to_answer():
    with pytest.raises(ValueError, match="no questions to answer"):
        agent.process_answers(scanned(CLEAN_SHOP), {})


def test_a_state_that_already_has_answers_is_refused():
    once = agent.process_answers(asked(CLEAN_SHOP), {})

    with pytest.raises(ValueError, match="already has answers"):
        agent.process_answers(once, {})


def test_answering_runs_no_tool_so_tracing_has_nothing_to_upload(monkeypatch):
    state = asked(CLEAN_SHOP)
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: True)
    monkeypatch.setattr(agent, "tool_dispatcher", lambda *args, **kwargs: pytest.fail("a tool was run"))

    assert [answer["question_id"] for answer in agent.process_answers(state, {})["answers"]] == [
        "endpoint_auth", "processing_basics"]


# ---------------------------------------------------------------------------
# What Agent 2's code may import
# ---------------------------------------------------------------------------

NETWORK_AND_PROCESS_MODULES = {"subprocess", "socket", "ssl", "urllib", "http", "httpx", "requests", "ftplib",
                               "smtplib", "xmlrpc", "multiprocessing", "asyncio", "webbrowser", "pty", "git", "pygit2",
                               "dulwich"}


def test_agent_2_has_no_network_process_or_model_code_of_its_own():
    """No model call and no network in Agent 2, and LangChain only behind the guard."""
    imported = {}
    for module in sorted(Path(agent.__file__).resolve().parent.glob("*.py")):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                imported.setdefault(name.split(".")[0], set()).add(module.name)

    forbidden = NETWORK_AND_PROCESS_MODULES | {"openai", "langsmith", "tenacity", "langchain", "langgraph",
                                               "langchain_openai"}
    assert {name: files for name, files in imported.items() if name in forbidden} == {}
    assert imported["langchain_core"] == {"agent.py"}  # behind the tracing guard
