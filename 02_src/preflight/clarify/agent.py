"""Agent 2's five tools and the call that runs them: ``generate_questions(state)``.

The tools follow the course's reference pattern, as Agent 1's do: each is a ``@tool``
with a docstring for its description, registered in ``tool_registry`` and called through ``tool_dispatcher``, which
says ``success``. Python runs them in the fixed order below, and no model chooses anything: Agent 2 runs no ReAct loop
and makes no model call.

Each tool carries Agent 1's tracing guard, imported rather than copied, and generate_questions checks again at call
time. A tool's arguments are the scan's findings, which LangSmith would upload if tracing were on (C3).

generate_questions adds ``questions`` and ``question_status`` and changes nothing Agent 1 wrote. A question that fails
its tool or a check costs only itself, and every question id gets a status, so a question that wasn't asked never
passes for one nobody needed.
"""

import copy
import logging

# Imported before any LangChain code: scanner.agent forces LangSmith tracing off for the process as it loads (C3).
from scanner.agent import _tracing_v2_is_enabled, tracing_guard

from langchain_core.tools import tool  # noqa: E402 - imported after the tracing guard is in place

from scanner import redact  # noqa: E402
from clarify import triggers  # noqa: E402

logger = logging.getLogger(__name__)

AGENT_1_KEYS = ("repo", "scan_status", "label_basis", "personal_data_fields", "third_party_sdks",
                "collection_endpoints", "consent_signals", "storage_hints", "unknowns")

# What question_status can say for each question.
ASKED, NOT_TRIGGERED, OVER_LIMIT, NO_EVIDENCE, FAILED, NOT_RUN = (
    "asked", "not_triggered", "over_limit", "no_evidence", "failed", "not_run")

# The required questions take one slot each, up to this many. processing_basics has its own slot and is never dropped:
# no finder can show purpose, legal basis or retention, so every repo needs them. With four required categories no
# question is over the limit today; the limit is for a fifth, such as a coverage question from team decision A or C.
MAX_REQUIRED = 4

# Where a pointer may point: the finding lists Agent 2 cites.
POINTER_KEYS = ("personal_data_fields", "third_party_sdks", "collection_endpoints", "consent_signals.evidence")


# ---------------------------------------------------------------------------
# The five tools
# ---------------------------------------------------------------------------

@tracing_guard
@tool
def find_national_id_question(personal_data_fields: list[dict[str, object]],
                              collection_endpoints: list[dict[str, object]]) -> dict[str, object]:
    """Decide whether to ask how the founder verifies national ID or Iqama numbers: asked when a stored column or a request key names one, citing each place."""
    return triggers.national_id_question(personal_data_fields, collection_endpoints)


@tracing_guard
@tool
def find_consent_question(consent_signals: dict[str, object], unknowns: list[str], scan_status: dict[str, object],
                          personal_data_fields: list[dict[str, object]],
                          collection_endpoints: list[dict[str, object]]) -> dict[str, object]:
    """Decide whether to ask where consent is asked for, checked on the server and stored: asked about each of those kinds the scan's consent evidence doesn't show."""
    return triggers.consent_question(consent_signals, unknowns, scan_status, personal_data_fields,
                                     collection_endpoints)


@tracing_guard
@tool
def find_auth_question(collection_endpoints: list[dict[str, object]]) -> dict[str, object]:
    """Decide whether to ask which routes should accept only signed-in users: asked when a route that takes data has no recognised sign-in check, one answer per route."""
    return triggers.auth_question(collection_endpoints)


@tracing_guard
@tool
def find_vendor_question(third_party_sdks: list[dict[str, object]],
                         storage_hints: list[dict[str, object]]) -> dict[str, object]:
    """Decide whether to ask where third-party services keep the data the app sends them: asked about each SDK no storage hint places, one answer per SDK."""
    return triggers.vendor_question(third_party_sdks, storage_hints)


@tracing_guard
@tool
def find_processing_question(unknowns: list[str], personal_data_fields: list[dict[str, object]],
                             collection_endpoints: list[dict[str, object]],
                             consent_signals: dict[str, object]) -> dict[str, object]:
    """Decide what to ask about the purpose, legal basis and retention period of the app's data: one answer each, for the ones no code can show, citing the data they cover."""
    return triggers.processing_question(unknowns, personal_data_fields, collection_endpoints, consent_signals)


# The order the questions are asked in, fixed here and never chosen by a model: (tool, question id, required, the
# state's keys the tool reads). question_status lists the questions in this order too.
TOOL_PLAN = (
    ("find_national_id_question", "national_id_verification", True, ("personal_data_fields", "collection_endpoints")),
    ("find_consent_question", "consent_mechanism", True,
     ("consent_signals", "unknowns", "scan_status", "personal_data_fields", "collection_endpoints")),
    ("find_auth_question", "endpoint_auth", True, ("collection_endpoints",)),
    ("find_vendor_question", "vendor_data_location", True, ("third_party_sdks", "storage_hints")),
    ("find_processing_question", "processing_basics", False,
     ("unknowns", "personal_data_fields", "collection_endpoints", "consent_signals")),
)

tool_registry = {
    "find_national_id_question": find_national_id_question,
    "find_consent_question": find_consent_question,
    "find_auth_question": find_auth_question,
    "find_vendor_question": find_vendor_question,
    "find_processing_question": find_processing_question,
}


def tool_dispatcher(tool_name: str, **kwargs):
    """Safe tool dispatcher with standardized response format."""
    if tool_name not in tool_registry:
        return {'status': 'error', 'tool': tool_name, 'error': f'Tool "{tool_name}" not found'}
    try:
        tool = tool_registry[tool_name]
        result = tool.run(kwargs) if hasattr(tool, 'run') else tool(**kwargs)
        return {'status': 'success', 'tool': tool_name, 'result': result}
    except Exception as e:
        return {'status': 'error', 'tool': tool_name, 'error': str(e)}


# ---------------------------------------------------------------------------
# generate_questions
# ---------------------------------------------------------------------------

def generate_questions(state: dict) -> dict:
    """Return Agent 1's state with ``questions`` and ``question_status`` added, and nothing else changed.

    Raises ValueError for a state that isn't Agent 1's, or that already has questions. Never raises otherwise: a tool
    that fails, or a question that fails a check, is logged and recorded as ``failed``, and the rest are still asked.
    """
    _check_new_agent_1_state(state)
    result = copy.deepcopy(state)
    question_ids = [question_id for _, question_id, _, _ in TOOL_PLAN]
    if _tracing_v2_is_enabled():
        logger.error("LangSmith tracing is on in this process, so no question was generated: every tool would upload the "
                     "scan's findings. Import scanner.agent or clarify.agent before any other LangChain code runs, or "
                     "start Python with LANGSMITH_TRACING=false")
        result["questions"] = []
        result["question_status"] = dict.fromkeys(question_ids, NOT_RUN)
        return result

    status, candidates = {}, {}
    for name, question_id, _, keys in TOOL_PLAN:
        status[question_id], question = _run(name, question_id, keys, result)
        if question is not None:
            candidates[question_id] = question

    result["questions"] = []
    required_asked = 0
    for _, question_id, required, _ in TOOL_PLAN:
        if question_id not in candidates:
            continue
        if required and required_asked == MAX_REQUIRED:
            status[question_id] = OVER_LIMIT
            continue
        required_asked += required
        status[question_id] = ASKED
        result["questions"].append(candidates[question_id])
    result["question_status"] = {question_id: status[question_id] for question_id in question_ids}
    return result


def _check_new_agent_1_state(state: dict) -> None:
    missing = [key for key in AGENT_1_KEYS if key not in state]
    if missing:
        raise ValueError(f"not an Agent 1 state: it has no {missing[0]}")
    if "questions" in state or "question_status" in state:
        raise ValueError("this state already has questions: generate_questions runs once per state, and never replaces "
                         "what it wrote")


def _run(name: str, question_id: str, keys: tuple, state: dict) -> tuple[str | None, dict | None]:
    """Run one tool and check what it returns: (its status, None), or (None, a question ready to ask)."""
    dispatched = tool_dispatcher(name, **{key: state[key] for key in keys})
    if dispatched["status"] != "success":
        logger.error("%s isn't asked: its tool %s failed (%s)", question_id, name, redact.redact(dispatched["error"]))
        return FAILED, None
    try:
        outcome = dispatched["result"]
        if outcome["question"] is None:
            return outcome["status"], None
        problems = _problems(outcome["question"], state)
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        problems = [f"it isn't shaped as the contract says ({type(error).__name__})"]
    if problems:
        logger.error("%s isn't asked, because it failed a check: %s", question_id, "; ".join(problems))
        return FAILED, None
    return None, outcome["question"]


def _problems(question: dict, state: dict) -> list[str]:
    """Every pointer must name the finding it copies, and no word may hold what redact() would mask (C2, C3).

    Places are named, never values: a value that failed the redaction check is the secret.
    """
    pointers = [(f"why_asked.evidence[{number}]", item) for number, item in enumerate(question["why_asked"]["evidence"])]
    pointers += [(f"parts[{number}].about", item["about"]) for number, item in enumerate(question["parts"])
                 if item["about"] is not None]
    problems = [f"{place} doesn't match the scan" for place, pointer in pointers if not _resolves(pointer, state)]

    words = copy.deepcopy(question)  # the pointers copy Agent 1's source exactly, so they're checked above instead
    del words["why_asked"]["evidence"]
    for item in words["parts"]:
        del item["about"]
    return problems + [f"{place} holds something redact() would mask" for place in redact.unredacted(words)]


def _resolves(pointer: dict, state: dict) -> bool:
    if pointer["key"] not in POINTER_KEYS:
        return False
    items = state["consent_signals"]["evidence"] if pointer["key"] == "consent_signals.evidence" else state[pointer["key"]]
    index = pointer["index"]
    return (0 <= index < len(items) and items[index]["source"] == pointer["source"]
            and items[index]["line"] == pointer["line"])


# ---------------------------------------------------------------------------
# process_answers
# ---------------------------------------------------------------------------

ANSWER_KEYS = ("choice", "text")


def process_answers(state: dict, answers: dict) -> dict:
    """Return the state with ``answers`` added: every asked question's parts, each answered or unanswered.

    ``answers`` holds what the founder gave, as ``{question_id: {part_id: {"choice": str, "text": str}}}``, with either key
    optional, and a part left out is unanswered: an honest "I don't know" is recorded as such, never forced into an
    answer. An answer is taken as given. Nothing judges it, and nothing is asked again. Only its shape is checked, and a
    submission that doesn't fit the questions is refused whole, adding nothing, because that is a mistake in whatever
    collected it, not the founder's. The founder's words pass through redact() as they're recorded, because answers
    travel to Agents 3 to 5 (C3). No LangChain code runs here, so there's nothing for tracing to upload.
    """
    if "questions" not in state or "question_status" not in state:
        raise ValueError("this state has no questions to answer: run generate_questions first")
    if "answers" in state:
        raise ValueError("this state already has answers: process_answers runs once per state, and never replaces what "
                         "it wrote")
    _check_answers_fit(state["questions"], answers)
    result = copy.deepcopy(state)
    result["answers"] = [
        {"question_id": question["id"],
         "parts": [_recorded(part, answers.get(question["id"], {}).get(part["id"], {})) for part in question["parts"]]}
        for question in state["questions"]
    ]
    return result


def _check_answers_fit(questions: list[dict], answers: dict) -> None:
    """Raise ValueError naming the first answer that doesn't fit the questions. It names the place, never the value."""
    asked = {question["id"]: {part["id"]: part for part in question["parts"]} for question in questions}
    if not isinstance(answers, dict):
        raise ValueError("answers must be keyed by question id")
    for question_id, parts in answers.items():
        if question_id not in asked:
            raise ValueError(f"no question {redact.redact(str(question_id))!r} was asked")
        if not isinstance(parts, dict):
            raise ValueError(f"{question_id}: its answers must be keyed by part id")
        for part_id, answer in parts.items():
            if part_id not in asked[question_id]:
                raise ValueError(f"{question_id} has no part {redact.redact(str(part_id))!r}")
            place, part = f"{question_id}.{part_id}", asked[question_id][part_id]
            if not isinstance(answer, dict) or set(answer) - set(ANSWER_KEYS):
                raise ValueError(f"{place}: an answer holds only a choice and its words")
            choice, text = answer.get("choice", ""), answer.get("text", "")
            if not isinstance(choice, str) or not isinstance(text, str):
                raise ValueError(f"{place}: a choice and its words must be text")
            if part["type"] == "text" and choice.strip():
                raise ValueError(f"{place}: a text part takes no choice")
            if part["type"] == "choice" and choice.strip() not in {"", *(option["value"] for option in part["options"])}:
                raise ValueError(f"{place}: that choice isn't one of the options the part offered")
            if part["type"] == "choice" and not choice.strip() and text.strip():
                raise ValueError(f"{place}: words were given without a choice")


def _recorded(part: dict, answer: dict) -> dict:
    choice, text = answer.get("choice", "").strip(), redact.redact(answer.get("text", "").strip())
    answered = bool(choice) if part["type"] == "choice" else bool(text)
    return {"part_id": part["id"], "status": "answered" if answered else "unanswered", "choice": choice,
            "text": text if answered else ""}
