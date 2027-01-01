"""Agent 5's two tools and the call that runs them: ``run_advisor(state)``.

The tools follow the course's reference pattern, as Agents 1, 2 and 4 do: each is a ``@tool`` with a docstring for
its description, registered in ``tool_registry`` and called through ``tool_dispatcher``, which says ``success``.
Both carry Agent 1's tracing guard, imported rather than copied, and run_advisor checks again at call time.

There is no model call. Agent 5 recommends; it never judges, and it never adds a fact Agent 4 did not establish.

    run_advisor(state) -> + "action_plan", "verdict", "verdict_reason", "disclaimer"

**Actions merge by fix, not by finding.** broken_shop reports the same eu-west-1 transfer five times, once per line
that names it, and Flask-O-shop reports Stripe twice because the package is in two manifests: a founder does not
have five transfer problems or two Stripes. Each action names every finding it closes, so nothing is lost by
merging, and a per-point count is never printed as a per-vendor one (EXPECTED.md, For Agent 4's author).
"""

import copy
import logging
from collections import Counter

# Imported before any LangChain code: scanner.agent forces LangSmith tracing off for the process as it loads (C3).
from scanner.agent import _tracing_v2_is_enabled, tracing_guard

from langchain_core.tools import tool  # noqa: E402 - imported after the tracing guard is in place

from advise import wording as w  # noqa: E402
from judge import rules  # noqa: E402
from judge import wording as jw  # noqa: E402
from scanner.collect import BINARY_SKIP, bundled_library  # noqa: E402

logger = logging.getLogger(__name__)

ADVISOR_KEYS = ("action_plan", "verdict", "verdict_reason", "disclaimer")
JUDGE_KEYS = ("findings", "judge_status")

# The statuses that mean a point was never actually judged, so no run carrying one can be called clean.
UNJUDGED = ("failed", "not_run")

# The key a pointer to one of the founder's answers carries (rag/pointers.py): what such a pointer names has no line.
ANSWERS = "answers"

SEVERITY_ORDER = {jw.HIGH: 0, jw.MEDIUM: 1, jw.LOW: 2, jw.NONE: 3}
EFFORT_ORDER = {w.SMALL: 0, w.MEDIUM: 1, w.LARGE: 2}


# ---------------------------------------------------------------------------
# The two tools
# ---------------------------------------------------------------------------

@tracing_guard
@tool
def build_action_plan(findings: list[dict], state: dict) -> list[dict]:
    """Turn the findings into a prioritised to-do list: one action per fix rather than per finding, each naming the file and line to change, ordered by severity and then by how much work it is."""
    return _plan(findings, state)


@tracing_guard
@tool
def decide_verdict(findings: list[dict], judge_status: dict, things_to_confirm: int | None = None,
                   scan_status: dict | None = None) -> dict:
    """Decide the one-line launch verdict from the findings' verdicts and severities, and say in one line what decided it. things_to_confirm is how many numbered items the plan asks the founder to confirm, which is the count the line gives; left out, it counts the unclear findings. scan_status is Agent 1's record of what the scan read: an all-clear needs every finder to have read everything."""
    return _verdict(findings, judge_status, things_to_confirm, scan_status)


tool_registry = {
    "build_action_plan": build_action_plan,
    "decide_verdict": decide_verdict,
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
# The call
# ---------------------------------------------------------------------------

def run_advisor(state: dict) -> dict:
    """Return the state with the four advisory keys added, and nothing else changed.

    Raises ValueError for a state Agent 4 hasn't judged, or one that already has a plan. Never raises otherwise: if
    a tool fails, the plan comes back empty and the verdict still says what it can, because a founder who gets no
    advice must not also be told everything is fine.
    """
    _check_new_state(state)
    result = copy.deepcopy(state)

    if _tracing_v2_is_enabled():
        logger.error("LangSmith tracing is on in this process, so no plan was built: the tools' arguments are the "
                     "findings and the founder's answers. Import scanner.agent, judge.agent or advise.agent before "
                     "any other LangChain code runs, or start Python with LANGSMITH_TRACING=false")
        return _finish(result, [], {"verdict": w.REVIEW, "verdict_reason": w.REASON_INCOMPLETE.format(
            count=len(result["findings"]))})

    plan = tool_dispatcher("build_action_plan", findings=result["findings"], state=result)
    if plan["status"] != "success":
        logger.error("building the action plan failed (%s), so the plan is empty and the verdict says what it can",
                     plan["error"])

    confirmations = (sum(1 for action in plan["result"] if action["kind"] == w.CONFIRM)
                     if plan["status"] == "success" else None)
    decided = tool_dispatcher("decide_verdict", findings=result["findings"], judge_status=result["judge_status"],
                              things_to_confirm=confirmations, scan_status=result.get("scan_status"))
    if decided["status"] != "success":
        logger.error("deciding the verdict failed (%s), so it falls back to the one that asks for a human",
                     decided["error"])

    return _finish(result,
                   plan["result"] if plan["status"] == "success" else [],
                   decided["result"] if decided["status"] == "success" else
                   {"verdict": w.REVIEW, "verdict_reason": w.REASON_INCOMPLETE.format(count=len(result["findings"]))})


def _finish(state: dict, plan: list[dict], decided: dict) -> dict:
    state["action_plan"] = plan
    state["verdict"] = decided["verdict"]
    state["verdict_reason"] = decided["verdict_reason"]
    state["disclaimer"] = w.DISCLAIMER
    return state


def _check_new_state(state: dict) -> None:
    missing = [key for key in JUDGE_KEYS if key not in state]
    if missing:
        raise ValueError(f"not an Agent 4 state: it has no {missing[0]}")
    if any(key in state for key in ADVISOR_KEYS):
        raise ValueError("this state already has an action plan: run_advisor runs once per state, and never "
                         "replaces what it wrote")


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------

def _plan(findings: list[dict], state: dict) -> list[dict]:
    """One action per fix, ordered by severity, then effort, then the order the findings came in."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for finding in findings:
        if finding["verdict"] == jw.SATISFIED:
            continue                      # there is nothing to do about a duty we found evidence for
        groups.setdefault(_group(finding, state), []).append(finding)

    actions = [_action(key, found, state, order) for order, (key, found) in enumerate(groups.items())]
    unread = binary_files(state.get("scan_status"))
    if unread:
        actions.append(_unread_files_action(unread, len(actions)))
    libraries = bundled_libraries(state.get("scan_status"))
    if libraries:
        actions.append(_bundled_libraries_action(libraries, len(actions)))
    actions.sort(key=lambda action: (SEVERITY_ORDER.get(action["severity"], 9),
                                     EFFORT_ORDER.get(action["effort"], 9),
                                     action["_order"]))
    return [{"rank": rank,
             **{key: action[key] for key in ("kind", "title", "severity", "effort", "what_to_change", "where",
                                             "finding_refs", "articles")}}
            for rank, action in enumerate(actions, start=1)]


def _group(finding: dict, state: dict) -> tuple[str, str]:
    """What makes two findings the same piece of work.

    A violation groups by what fixes it (_fix_name). Everything else groups by its resolve_by kind, which is already
    the answer to "what would settle this": five lines naming the same eu-west-1 transfer are one assessment to write,
    and two Stripe entries in two manifests are one agreement to sign. The kind is deliberately all that is read --
    grouping by vendor as well would split "assess your transfers" into one action per destination, which is a longer
    list saying the same thing.
    """
    if finding["verdict"] == jw.VIOLATED:
        return w.FIX, _fix_name(finding, state)
    return w.CONFIRM, (finding.get("resolve_by") or {}).get("kind", "")


def _fix_name(finding: dict, state: dict) -> str:
    """What fixes a violation, so that no violation is ever left with nothing to do.

    1. The rule that found it, because a rule is one thing the founder did.
    2. A legal-basis point the model judged violated when the founder named no ground (none_apply or not_sure):
       NO_LEGAL_BASIS, choose a basis before processing, so the plan never says there is nothing to recommend.
    3. Any other violation the model found: the duty most of its articles state, a tie going to the duty that ranks
       first in Agent 4's KIND_PRIORITY. It is not the highest-ranked duty alone, because a thing to confirm and a
       breach are different questions: flask-base's first_name kept IR 8(1), IR 8(2), LAW 18(2) and LAW 12, and the
       model's own summary put the breach in the retention the founder answered ("retained forever") before the
       notice that LAW 12 would put first.
    4. A violation with no article that states a duty: its point kind's default, as for a thing to confirm.
    """
    if finding.get("rule"):
        return finding["rule"]
    point = next((point for point in state.get("legal_points") or []
                  if point.get("finding_ref") == finding.get("finding_ref")), {})
    if point.get("kind") == "legal_basis" and rules.legal_basis(state) in rules.NO_BASIS_CHOICES:
        return w.NO_LEGAL_BASIS
    duties = Counter(duty for duty in map(_duty, finding.get("articles") or []) if duty)
    if duties:
        return min(duties, key=lambda duty: (-duties[duty], _rank(duty)))
    return jw.KIND_DEFAULTS.get(point.get("kind", ""), "")


def _duty(article: dict) -> str:
    """The resolve_by kind an article states, from Agent 4's own table, the Transfer Regulation being one duty."""
    citation = article.get("citation") or {}
    if citation.get("doc") == jw.TRANSFER_DOC:
        return jw.TRANSFER_SAFEGUARDS
    return jw.ARTICLE_KINDS.get((citation.get("doc"), citation.get("article")), "")


def _rank(duty: str) -> int:
    return jw.KIND_PRIORITY.index(duty) if duty in jw.KIND_PRIORITY else len(jw.KIND_PRIORITY)


def _action(key: tuple[str, str], found: list[dict], state: dict, order: int) -> dict:
    kind, name = key
    # The most serious finding in the group sets the action's severity: merging must never bury one.
    severity = min((finding["severity"] for finding in found), key=lambda s: SEVERITY_ORDER.get(s, 9))
    return {
        "_order": order,
        "kind": kind,
        "title": _title(kind, name, state),
        "severity": severity,
        "effort": w.EFFORT.get(name, w.MEDIUM),
        "what_to_change": _what_to_change(kind, name, found, state),
        "where": _where(found, state),
        "finding_refs": [finding["finding_ref"] for finding in found],
        "articles": _articles(found),
    }


def _unread_files_action(files: list[str], order: int) -> dict:
    """The binary files the scan skipped, as one thing to confirm. No finding is behind it, so it closes none, cites no
    article and is low, after every action made from findings; and a file has no
    line, so each is named in its own line to confirm rather than under "where"."""
    one = len(files) == 1
    change = w.CHANGES[w.UNREAD_FILES].format(these_files="this file" if one else "these files",
                                              they_are="it is" if one else "they are", them="it" if one else "them")
    lines = [change] + [w.CONFIRM_LINE.format(fact=w.UNREAD_FILE_FACT.format(file=file)) for file in files]
    return {"_order": order, "kind": w.CONFIRM, "title": w.TITLES[w.UNREAD_FILES], "severity": w.FROM_THE_SCAN_SEVERITY,
            "effort": w.EFFORT[w.UNREAD_FILES], "what_to_change": "\n".join(lines), "where": [], "finding_refs": [],
            "articles": []}


def _bundled_libraries_action(libraries: dict[str, list[str]], order: int) -> dict:
    """The bundled copies of published libraries the scan did not read as the founder's code, as one thing to confirm.

    One line per library, not per file: flask-base's CKEditor is 142 files, and the founder confirms the library once.
    Like the binary files, no finding is behind it, so it closes none, cites no article and is low.
    """
    lines = [w.CHANGES[w.BUNDLED_LIBRARIES]]
    for library, sources in sorted(libraries.items()):
        one = len(sources) == 1
        lines.append(w.CONFIRM_LINE.format(fact=w.BUNDLED_LIBRARY_FACT.format(
            library=library, files="file" if one else "files", where=_under(sources), are="is" if one else "are",
            them="it" if one else "them")))
    return {"_order": order, "kind": w.CONFIRM, "title": w.TITLES[w.BUNDLED_LIBRARIES],
            "severity": w.FROM_THE_SCAN_SEVERITY, "effort": w.EFFORT[w.BUNDLED_LIBRARIES],
            "what_to_change": "\n".join(lines), "where": [], "finding_refs": [], "articles": []}


def _under(sources: list[str]) -> str:
    """Where a library's files are: the one file, or the folder they all sit under, with how many there are."""
    if len(sources) == 1:
        return f"at {sources[0]}"
    folder = sources[0].rsplit("/", 1)[0]
    while folder and not all(source.startswith(folder + "/") for source in sources):
        folder = folder.rsplit("/", 1)[0] if "/" in folder else ""
    return f"under {folder}/ ({len(sources)} files)" if folder else f"in {len(sources)} places"


def _title(kind: str, name: str, state: dict | None = None) -> str:
    """A fix never shares a title with a thing to confirm: every duty has a fix title.

    The legal-basis confirmation after "none of these apply" or "we're not sure" has a title of its own, because there
    is no "your legal basis" to check.
    """
    if kind == w.FIX:
        return w.FIX_TITLES.get(name) or w.FIX_TITLES[""]
    if name in w.TITLES_NO_BASIS and rules.legal_basis(state or {}) in rules.NO_BASIS_CHOICES:
        return w.TITLES_NO_BASIS[name]
    return w.TITLES.get(name, w.TITLES[""])


def _what_to_change(kind: str, name: str, found: list[dict], state: dict) -> str:
    """What to do, not what the law says, with each finding's own thing to confirm under it.

    A group whose findings include a storage line Agent 1 placed inside the Kingdom opens by saying so, with the
    city, before anything still open. The location is settled; the list under it
    is not, and a founder must never read the one as doubt about the other.
    """
    if kind == w.FIX:
        return w.FIX_CHANGES.get(name) or w.CHANGES.get(name, w.CHANGES[""])

    lines = []
    cities = _cities(found, state) if name in w.IN_KINGDOM_KINDS else []
    if cities:
        lines.append(w.IN_KINGDOM_FIRST.format(cities=_listed(cities)))
    lines.append(w.CHANGES.get(name, w.CHANGES[""]))
    for fact in _facts(found, name):
        lines.append(w.CONFIRM_LINE.format(fact=fact))
    return "\n".join(lines)


def _facts(found: list[dict], kind: str) -> list[str]:
    """Each finding's own fact, in order, without repeating one two findings share.

    The unnamed form of a fact -- "wherever you collect it" -- is what a finding says when nothing in it names a
    place. Beside facts that do name places it adds nothing, so it is left out whenever the list has any other.
   On its own it stays: it is then the only thing there is to confirm.
    """
    facts = []
    for finding in found:
        fact = (finding.get("resolve_by") or {}).get("fact", "")
        if fact and fact not in facts:
            facts.append(fact)
    generic = jw.UNNAMED_FACTS.get(kind)
    if generic in facts and len(facts) > 1:
        facts.remove(generic)
    return facts


def _cities(found: list[dict], state: dict) -> list[str]:
    cities = []
    for finding in found:
        city = rules.in_kingdom_city(finding, state)
        if city and city not in cities:
            cities.append(city)
    return cities


def _where(found: list[dict], state: dict) -> list[dict]:
    """The file and line to change, one per finding that has one, in order and without repeats.

    A thing to confirm is about what its resolve_by names. When that is the founder's own answer, as for the check that
    a legal basis covers every use, it has no line, and the report names the question it rests on instead. A fix has no
    resolve_by, and names the first line
    its finding cites, which is what a rule read: the analytics package that takes a use beyond a contract basis.
    """
    places = []
    for finding in found:
        if (((finding.get("resolve_by") or {}).get("about")) or {}).get("key") == ANSWERS:
            continue
        for pointer, _ in rules.evidence_items(finding, state):
            if pointer.get("source") and pointer.get("line"):
                place = {"source": pointer["source"], "line": pointer["line"]}
                if place not in places:
                    places.append(place)
                break
    return places


def _articles(found: list[dict]) -> list[str]:
    """The articles behind this action, for a founder who wants to read them, in order and without repeats."""
    displays = []
    for finding in found:
        for article in finding["articles"]:
            if article["display"] not in displays:
                displays.append(article["display"])
    return displays


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


# ---------------------------------------------------------------------------
# The verdict
# ---------------------------------------------------------------------------

def _verdict(findings: list[dict], judge_status: dict, things_to_confirm: int | None = None,
             scan_status: dict | None = None) -> dict:
    """The launch verdict, as a Python rule, and one line saying what decided it.

    A high-severity violation is the only thing that says do not launch. A high-severity *unclear* never does: we
    will not tell a founder they cannot launch on something we could not determine -- but it does keep them out of
    "No major issues found", and the line below names it, so it is never buried.

    "No major issues found" also requires that every point was actually judged. A run where points failed and the
    rest came back clean must never read as a clean bill of health: that is the failure scan_status exists to
    prevent, one agent further down.

    It also requires that the scan read what it was meant to read: every finder ok,
    and no file the collector skipped except a binary one. A clinic API whose ten routes went unread was told "No major
    issues found" in five runs of five. What was not read is named in the line whatever the verdict, and on its own it
    is "Review before launch". scan_status left out -- a direct call that has none -- asks nothing of the scan.
    """
    violations = [f for f in findings if f["verdict"] == jw.VIOLATED]
    unclear = [f for f in findings if f["verdict"] == jw.UNCLEAR]
    satisfied = [f for f in findings if f["verdict"] == jw.SATISFIED]
    high_violations = [f for f in violations if f["severity"] == jw.HIGH]
    high_unclear = [f for f in unclear if f["severity"] == jw.HIGH]
    unjudged = [ref for ref, status in judge_status.get("points", {}).items() if status in UNJUDGED]

    # The line counts what the founder sees: numbered things to confirm, not the findings grouped under them.
    rest = _rest(len(unclear) if things_to_confirm is None else things_to_confirm, len(satisfied))
    if unjudged:
        rest = w.REASON_INCOMPLETE.format(count=len(unjudged)) + " " + rest
    unread = unread_code(scan_status)
    if unread:
        rest = w.REASON_UNREAD.format(what="; ".join(unread)) + " " + rest

    if high_violations:
        return {"verdict": w.NOT_READY,
                "verdict_reason": w.REASON_NOT_READY.format(
                    violations=_count("violation", len(high_violations)).capitalize(), rest=rest)}
    if violations:
        return {"verdict": w.REVIEW,
                "verdict_reason": w.REASON_REVIEW_VIOLATION.format(
                    violations=_count("violation", len(violations)).capitalize(),
                    unclear=_count("unclear", len(unclear)), rest=rest)}
    if high_unclear:
        return {"verdict": w.REVIEW,
                "verdict_reason": w.REASON_REVIEW_UNCLEAR.format(
                    high=_count("high", len(high_unclear)), rest=rest)}
    if unjudged or unread:
        logger.info("%d point(s) were never judged and %d part(s) of the code were not read, so this run cannot be "
                    "called clean however little was found", len(unjudged), len(unread))
        return {"verdict": w.REVIEW, "verdict_reason": rest}
    return {"verdict": w.NO_MAJOR_ISSUES, "verdict_reason": w.REASON_NO_MAJOR.format(rest=rest)}


def unread_code(scan_status: dict | None) -> list[str]:
    """What the scan was meant to read and did not, in the words the verdict line uses; [] when it read everything.

    Every finder must be ok. A finder that did not report a status counts as not having read, because a missing status
    is not evidence of a full read. The collector's own skips count too, except a binary file, which no finder was
    meant to read, and a bundled copy of a published library, which is not the founder's code:
    binary_files and bundled_libraries list those under things to confirm instead.
    """
    if scan_status is None:
        return []
    tools, skipped = scan_status.get("tools") or {}, scan_status.get("skipped") or []
    said = []
    for key, finder in w.FINDER_NAMES.items():
        if tools.get(key) == "ok":
            continue
        files = sorted({str(entry["source"]) for entry in skipped if entry.get("tool") == key and entry.get("source")})
        said.append(w.UNREAD_BY_FINDER.format(finder=finder, files=_listed(files)) if files
                    else w.UNREAD_FINDER_FAILED.format(finder=finder))
    code = sorted({str(entry["source"]) for entry in skipped
                   if entry.get("tool") == "collect_files" and entry.get("source") and not _is_binary(entry)
                   and not bundled_library(entry.get("reason", ""))})
    if code:
        said.append(w.UNREAD_BY_COLLECTOR.format(files=_listed(code)))
    return said


def binary_files(scan_status: dict | None) -> list[str]:
    """The binary files the collector skipped, which block nothing and are listed under things to confirm."""
    skipped = (scan_status or {}).get("skipped") or []
    return sorted({str(entry["source"]) for entry in skipped if _is_binary(entry) and entry.get("source")})


def bundled_libraries(scan_status: dict | None) -> dict[str, list[str]]:
    """{library: its files} for the bundled copies of published libraries the collector skipped, which block nothing
    and are listed under things to confirm, once per library."""
    found: dict[str, set[str]] = {}
    for entry in (scan_status or {}).get("skipped") or []:
        library = bundled_library(entry.get("reason", "")) if entry.get("tool") == "collect_files" else None
        if library and entry.get("source"):
            found.setdefault(library, set()).add(str(entry["source"]))
    return {library: sorted(sources) for library, sources in found.items()}


def _is_binary(entry: dict) -> bool:
    return entry.get("tool") == "collect_files" and str(entry.get("reason", "")).endswith(BINARY_SKIP)


def _rest(unclear: int, satisfied: int) -> str:
    """The tail of the verdict line, saying a count of none by leaving it out rather than printing a zero.

    It always starts a sentence -- after the verdict's own sentence, or first -- so its first letter is a capital.
    """
    confirmations = _count("confirmation", unclear)
    found = _count("satisfied", satisfied)
    if unclear and satisfied:
        line = w.REST_BOTH.format(confirmations=confirmations, satisfied=found)
    elif unclear:
        line = w.REST_CONFIRMATIONS.format(confirmations=confirmations)
    elif satisfied:
        line = w.REST_SATISFIED.format(satisfied=found)
    else:
        line = w.REST_NEITHER
    return line[:1].upper() + line[1:]


def _count(noun: str, count: int) -> str:
    one, many = w.NOUNS[noun]
    return one if count == 1 else many.format(count=count)
