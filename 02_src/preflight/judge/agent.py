"""Agent 4's five tools and the call that runs them: ``run_judge(state)``.

The tools follow the course's reference pattern, as Agents 1 and 2 do: each is a
``@tool`` with a docstring for its description, registered in ``tool_registry`` and called through
``tool_dispatcher``, which says ``success``. Python runs them in the fixed order below, once per legal point. There is
no ReAct loop: what gets judged is Agent 3's list of points, in its order, then the points Agent 3 looked for and
found nothing for (``legal_unmatched``), and the model decides nothing about which.

Each tool carries Agent 1's tracing guard, imported rather than copied, and run_judge checks again at call time: a
tool's arguments here are the scan's findings and the founder's answers, which LangSmith would upload if tracing were
on (C3).

run_judge adds ``findings``, ``judge_status`` and ``judge_searches`` and changes nothing an earlier agent wrote. A
point whose model call fails costs only itself: it is recorded ``failed``, comes back unclear with its severity
intact, and the rest are still judged. That is the fallback rule Agent 1 states and this inherits -- downstream always
receives something contract-shaped.

Python decides where a founder's own answer settles a point, and beats the model there: the two rules on the
legal-basis point, and the four rules on one point in rules.point_rule, applied by with_point_rule.

When the gate drops every article for a point, ``judge.search`` asks Agent 3 to look again, at most twice, with a
query written from the gate's own drop reasons. **A rescue changes the articles and the fact to confirm, never the
verdict or the severity** (the answer key's rule): the point was unclear because nothing applied and it stays
unclear, but it now has something to cite. Every attempt is recorded in ``judge_searches``, so the report
regenerates from the saved state without searching again.

A point in ``legal_unmatched`` is judged like a point that arrived with no article: unclear with the severity its own
facts earn, searched again, and shown, so a point the system knew about never vanishes from the report or lets it read
"No major issues found".
"""

import copy
import logging

# Imported before any LangChain code: scanner.agent forces LangSmith tracing off for the process as it loads (C3).
from scanner.agent import _tracing_v2_is_enabled, tracing_guard

from langchain_core.tools import tool  # noqa: E402 - imported after the tracing guard is in place

from judge import gate, rules, search  # noqa: E402
from judge import wording as w  # noqa: E402

logger = logging.getLogger(__name__)

AGENT_3_KEYS = ("legal_points", "legal_matches", "legal_unmatched", "legal_definitions", "legal_retrieval")
JUDGE_KEYS = ("findings", "judge_status", "judge_searches")

# What judge_status.points can say for each point.
JUDGED, NO_ARTICLES, FAILED, NOT_RUN = "judged", "no_articles", "failed", "not_run"

CURATED = "curated"


# ---------------------------------------------------------------------------
# The five tools
# ---------------------------------------------------------------------------

@tracing_guard
@tool
def judge_legal_point(point: dict, matches: list[dict], state: dict) -> dict:
    """Judge one legal point against the articles Agent 3 delivered for it: which of them apply, one reason each, and the verdict, summary and reasons the point is unclear."""
    return gate.judge(point, matches, state, gate.make_client())


@tracing_guard
@tool
def apply_judgment_rules(state: dict) -> dict:
    """Decide the legal-basis point in Python where a rule settles it: legitimate interest beside Sensitive Data, or a stated purpose the claimed contract basis doesn't cover. Returns the rule, its verdict, summary and articles, or nothing."""
    return rules.deterministic(state) or {}


@tracing_guard
@tool
def rate_severity(point: dict, state: dict, verdict: str) -> str:
    """Rate how much a point matters from its own facts alone: high for the Law's Sensitive Data, a national ID or Iqama number, data leaving the Kingdom, or a use with no legal basis; none when satisfied; medium otherwise."""
    return rules.severity(point, state, verdict)


@tracing_guard
@tool
def choose_resolve_by(point: dict, state: dict, kept: list[dict]) -> dict:
    """Pick the one fact that would settle an unclear point, as a statement Agent 5 prints under things to confirm."""
    return rules.resolve_by(point, state, kept)


@tracing_guard
@tool
def search_again(finding: dict, point: dict, state: dict) -> dict:
    """Ask Agent 3 to search again for a point whose articles were all dropped: a new query written from the gate's own drop reasons, run through Agent 3's own retrieval so every scope still applies, at most twice."""
    records, kept = search.research(finding, point, state, gate.make_client())
    return {"records": records, "kept": kept}


tool_registry = {
    "judge_legal_point": judge_legal_point,
    "apply_judgment_rules": apply_judgment_rules,
    "rate_severity": rate_severity,
    "choose_resolve_by": choose_resolve_by,
    "search_again": search_again,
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

def run_judge(state: dict, searching_off: bool = False) -> dict:
    """Return the state with ``findings``, ``judge_status`` and ``judge_searches`` added, and nothing else changed.

    Raises ValueError for a state Agent 3 hasn't written, or one that already has findings. Never raises otherwise.

    ``searching_off`` skips the re-search loop, so a run can be scored with and without it off one saved state.
    """
    _check_new_state(state)
    result = copy.deepcopy(state)
    points = result["legal_points"]
    unmatched = list(result.get("legal_unmatched") or [])

    if _tracing_v2_is_enabled():
        logger.error("LangSmith tracing is on in this process, so nothing was judged: every tool would upload the "
                     "scan's findings and the founder's answers. Import scanner.agent or judge.agent before any "
                     "other LangChain code runs, or start Python with LANGSMITH_TRACING=false")
        return _finish(result, [], {ref: NOT_RUN for ref in [point["finding_ref"] for point in points] + unmatched},
                       "", [])

    matches = _matches_by_point(result)
    rule = _rule_for_basis_point(result)
    findings, status, model, searches = [], {}, "", []

    # Rebuilt with Agent 3's own code, and judged after Agent 3's own points, like a point that arrived with no article.
    rebuilt, lost = search.unmatched_points(result)
    for point in points + rebuilt:
        finding, point_status, said_by = _judge_one(point, matches.get(point["finding_ref"], []), result, rule)
        model = model or said_by
        if point_status == NO_ARTICLES and not searching_off:
            finding, point_status, records = _search_again(finding, point, result)
            searches.extend(records)
        findings.append(finding)
        status[point["finding_ref"]] = point_status
    for ref in lost:
        logger.error("%s is in legal_unmatched but this state no longer builds it, so it is recorded as failed: it was "
                     "never judged, and the report says so", ref)
        status[ref] = FAILED

    cross_border = rules.cross_border_finding(result)
    if cross_border:
        findings.append(cross_border)
        logger.info("every region this repo names is inside the Kingdom, so cross-border transfer is issued "
                    "satisfied and LAW 29 is cited by direct lookup: Agent 3's scope means it delivered none")

    return _finish(result, findings, status, model, searches)


def _judge_one(point: dict, matches: list[dict], state: dict, rule: dict | None) -> tuple[dict, str, str]:
    """One point's finding, its status and the model its reply reported. Never raises."""
    ref = point["finding_ref"]
    answer, failed, model = _ask_gate(ref, point, matches, state)
    curated = point.get("query_builder") == CURATED

    kept, dropped = answer["kept"], answer["dropped"]
    if curated and dropped:
        # A curated point's articles were looked up from the founder's own answer and verified by hand against the
        # indexed chunks, because a search written from the scan's evidence cannot be relied on to find the ground
        # they claimed. Letting the gate drop one would throw away the article we are surest of.
        logger.info("%s is curated, so its %d article(s) are kept whatever the gate said", ref, len(dropped))
        kept = kept + [{"match_id": article["match_id"], "citation": _citation_of(article, matches),
                        "display": article["display"], "why": w.CURATED_WHY,
                        "text": _text_of(article, matches)} for article in dropped]
        dropped = []

    applied = rule if (rule and point.get("kind") == "legal_basis") else None
    if applied:
        logger.info("%s is decided by the rule %s, which overrides what the model said", ref, applied["rule"])

    applied_articles = applied["articles"] if applied else []
    articles = _merge_articles(kept, applied_articles) if applied else kept

    # The status is decided here rather than in _ask_gate, because what a point ends with is what matters: a curated
    # point whose articles were restored has articles, whatever the gate said about them, and a re-search would be
    # searching for what it already holds.
    point_status = FAILED if failed else (JUDGED if articles else NO_ARTICLES)
    if point_status == NO_ARTICLES and not failed:
        logger.info("%s ends with no article that applies, out of %d delivered", ref, len(matches))

    # An empty gate is a statement about our retrieval, not about the founder's compliance, so it can never claim a
    # duty is met nor accuse on no article. rules.severity still gives the point the severity its own facts earn.
    verdict = applied["verdict"] if applied else (w.UNCLEAR if point_status != JUDGED else answer["verdict"])
    summary = applied["summary"] if applied else _summary(answer, point_status)
    because = _because(answer, point_status) if verdict == w.UNCLEAR else []
    resolve = rules.resolve_by(point, state, articles) if verdict == w.UNCLEAR else None
    finding = {
        "finding_ref": ref,
        "verdict": verdict,
        "severity": rules.severity(point, state, verdict),
        "status": point_status,
        "searched_again": 0,
        "summary": summary,
        "basis": "rule" if applied else "model",
        "rule": applied["rule"] if applied else None,
        "articles": articles,
        "articles_dropped": dropped,
        # A rule that fired because of a line in the code cites that line too, beside the point's own evidence, or
        # Agent 5 has a fix it cannot tell the founder where to make.
        "evidence": _evidence(point, applied),
        "unclear_because": because,
        "resolve_by": resolve,
    }
    finding = with_point_rule(finding, point, state)
    return finding, finding["status"], model


def with_point_rule(finding: dict, point: dict, state: dict) -> dict:
    """The finding with the rule that decides its point from the founder's own answers applied, if one does.

    rules.point_rule has the four rules and why. A rule that decides the point beats
    whatever the model said and adds the articles it cites, which also means the point has something to cite and is
    not searched again; one that only forbids a violation leaves any other verdict alone. A finding a rule already
    decided -- the legal-basis rules -- is left as it is. The saved runs are re-ruled through this same function when
    a change is proved on them, so the proof and run_judge cannot disagree.
    """
    if finding.get("basis") == "rule":
        return finding
    ruled = rules.point_rule(point, state)
    if not ruled or ruled["only_when"] not in (None, finding["verdict"]):
        return finding
    logger.info("%s is decided by the rule %s, from the founder's own answer", finding["finding_ref"], ruled["rule"])
    articles = _merge_articles(finding["articles"], ruled["articles"]) if ruled["articles"] else finding["articles"]
    verdict = ruled["verdict"]
    status = JUDGED if finding["status"] == NO_ARTICLES and articles else finding["status"]
    # The evidence is left as it is: each of these rules reads only the point's own pointers, which it already carries.
    return dict(finding, verdict=verdict, severity=rules.severity(point, state, verdict), status=status,
                summary=ruled["summary"], basis="rule", rule=ruled["rule"], articles=articles,
                unclear_because=ruled["because"] if verdict == w.UNCLEAR else [],
                resolve_by=rules.resolve_by(point, state, articles) if verdict == w.UNCLEAR else None)


def _evidence(point: dict, applied: dict | None) -> list[dict]:
    """The point's own pointers, then any the rule read that the point does not already carry."""
    evidence = copy.deepcopy(point.get("evidence", []))
    for pointer in (applied or {}).get("evidence", []):
        if pointer not in evidence:
            evidence.append(copy.deepcopy(pointer))
    return evidence


def _summary(answer: dict, point_status: str) -> str:
    if point_status == FAILED:
        return w.FAILED_SUMMARY
    return answer["summary"] or (w.NO_ARTICLES_SUMMARY if point_status == NO_ARTICLES else "")


def _because(answer: dict, point_status: str) -> list[str]:
    if point_status == FAILED:
        return [w.FAILED_BECAUSE]
    if point_status == NO_ARTICLES:
        return answer["unclear_because"] or [w.NO_ARTICLES_BECAUSE]
    return answer["unclear_because"]


def _ask_gate(ref: str, point: dict, matches: list[dict], state: dict) -> tuple[dict, bool, str]:
    """The gate's answer, or an empty one when it failed or there was nothing to judge, and whether it failed.

    A failure costs this point alone: it comes back unclear with its severity intact and the rest are still judged,
    which is the fallback rule Agent 1 states and this inherits.
    """
    empty = {"verdict": w.UNCLEAR, "summary": "", "unclear_because": [], "kept": [], "dropped": [], "model": ""}
    if not matches:
        logger.info("%s arrived with no article at all, so there was nothing to judge", ref)
        return empty, False, ""

    reply = tool_dispatcher("judge_legal_point", point=point, matches=matches, state=state)
    if reply["status"] != "success":
        logger.error("judging %s failed (%s), so it comes back unclear with its severity intact and the other "
                     "points are still judged", ref, reply["error"])
        return empty, True, ""
    return reply["result"], False, reply["result"]["model"]


def _merge_articles(kept: list[dict], from_rule: list[dict]) -> list[dict]:
    """The point's own articles plus the rule's, deduplicated by citation, with the rule's reason winning.

    A rule's article is usually one the point already carries -- purpose_beyond_basis cites LAW 6(2), which is also
    the curated article for that same answer -- so without this the founder would read one article twice, once with
    each reason.
    """
    by_citation = {_key(article["citation"]): article for article in kept}
    for article in from_rule:
        by_citation[_key(article["citation"])] = article
    return list(by_citation.values())


def _key(citation: dict) -> tuple:
    return citation.get("doc"), citation.get("article"), citation.get("paragraph")


def _citation_of(article: dict, matches: list[dict]) -> dict:
    return next((match["citation"] for match in matches if match["id"] == article["match_id"]), {})


def _text_of(article: dict, matches: list[dict]) -> str:
    return next((match.get("text", "") for match in matches if match["id"] == article["match_id"]), "")


def _matches_by_point(state: dict) -> dict[str, list[dict]]:
    """Every entry of legal_matches, grouped by its point and ordered by rank. The whole list is read, never a subset.

    There is no context budget: token limits are not a constraint on this project, and naming a subset is the failure
    the append decision ended (EXPECTED.md, For Agent 4's author).
    """
    grouped: dict[str, list[dict]] = {}
    for match in state["legal_matches"]:
        grouped.setdefault(match["finding_ref"], []).append(match)
    for found in grouped.values():
        found.sort(key=lambda match: match.get("rank", 0))
    return grouped


def _rule_for_basis_point(state: dict) -> dict | None:
    reply = tool_dispatcher("apply_judgment_rules", state=state)
    if reply["status"] != "success":
        logger.error("the deterministic rules failed (%s), so no rule was applied", reply["error"])
        return None
    return reply["result"] or None


def _finish(state: dict, findings: list[dict], status: dict, model: str, searches: list[dict]) -> dict:
    retried = {record["finding_ref"] for record in searches}
    rescued = {finding["finding_ref"] for finding in findings if finding["searched_again"] and finding["articles"]}
    state["findings"] = findings
    state["judge_status"] = {
        "points": status,
        "model": model,
        "articles_kept": sum(len(finding["articles"]) for finding in findings),
        "articles_dropped": sum(len(finding["articles_dropped"]) for finding in findings),
        "index_chunks_hash": state.get("legal_retrieval", {}).get("index_chunks_hash", ""),
        "searches": {"points_retried": len(retried), "attempts": len(searches),
                     "points_rescued": len(rescued)},
    }
    state["judge_searches"] = searches
    return state


def _search_again(finding: dict, point: dict, state: dict) -> tuple[dict, str, list[dict]]:
    """Ask Agent 3 to look again for a point the gate emptied, and take the articles if it finds any.

    **A rescue changes the articles and the fact to confirm, and never the verdict or the severity** (the key's
    rule, the user's decision). The point was unclear because nothing applied, and it stays unclear; what changes is
    that it now has something to cite and a better fact to confirm. The verdict the gate offered on the re-search is
    recorded in judge_searches, so a disagreement is visible rather than silently applied.
    """
    reply = tool_dispatcher("search_again", finding=finding, point=point, state=state)
    if reply["status"] != "success":
        logger.error("searching again for %r failed (%s), so it stays as it was", finding["finding_ref"],
                     reply["error"])
        return finding, NO_ARTICLES, []

    records, kept = reply["result"]["records"], reply["result"]["kept"]
    finding = dict(finding, searched_again=len([r for r in records if r["query"]]))
    if not kept:
        return finding, NO_ARTICLES, records

    finding["articles"] = kept
    finding["status"] = JUDGED               # and judge_status.points says the same: they may never disagree
    finding["resolve_by"] = rules.resolve_by(point, state, kept)
    # The severity is left as it was: it comes from the point's own facts, and a rescue changes none of them.
    finding["summary"] = finding["summary"] or w.NO_ARTICLES_SUMMARY
    return finding, JUDGED, records


def _check_new_state(state: dict) -> None:
    missing = [key for key in AGENT_3_KEYS if key not in state]
    if missing:
        raise ValueError(f"not an Agent 3 state: it has no {missing[0]}")
    if any(key in state for key in JUDGE_KEYS):
        raise ValueError("this state already has findings: run_judge runs once per state, and never replaces what "
                         "it wrote")
