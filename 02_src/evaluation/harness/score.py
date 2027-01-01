"""Scoring Agent 4 and Agent 5, offline, from saved states.

Nothing here calls a model. The runs are made once by ``run_eval.py``, which saves every state, and everything below
is computed from those files -- the rule Agent 3 set and Agent 4 inherits: the saved state is the record, because
the model is not deterministic at temperature 0 and a rerun would not reproduce.

Seven things are measured, and each is reported as a spread across runs rather than as one number:

    verdict_stability(runs, key)      how many runs gave each repo its keyed launch verdict
    false_all_clear(runs, key)        every run that said "No major issues found" where the key says otherwise
    flips(runs)                       every point whose verdict, severity or no_articles status moved between runs
    accuracy(run, key)                per run: exact (verdict, severity) matches, and the two dangerous directions
    gate(run, labels, points)         per run: what the relevance gate kept and dropped, against the signed labels
    rescues(runs, labels)             every article the re-search loop added, marked
    over_caution(runs, key)           every point the key calls satisfied that a run called unclear, with its reason

**The two dangerous directions are counted apart and must be zero.** ``satisfied`` where the key says ``violated``
tells a founder a duty is met when it is not. ``violated`` where the key says ``satisfied`` is the one EXPECTED.md
calls the failure that hurts founders most: a violation reported against a founder who complies.

**So is a third, at the launch verdict, and on its own** (the user's decision, 2026-09-23): "No major issues found"
where the key says "Not ready to launch" or "Review before launch". The per-point directions cannot see it -- an
``unclear`` where the key says ``violated`` is neither of them -- yet the report can still tell a founder who does not
comply that they are fine. That false all-clear is the worst thing this product can do.
"""

from __future__ import annotations

import json
from pathlib import Path

from advise.wording import NO_MAJOR_ISSUES, NOT_READY, REVIEW

EVALUATION = Path(__file__).resolve().parent.parent
REPO = EVALUATION.parent
PROJECT = REPO / "preflight"
LABELS = EVALUATION / "agent3" / "labels"

# broken_shop is dev: every part of Agent 1 was tuned on it, so its gate numbers are never pooled with the others'.
TEST_REPOS = ("clean_shop", "flask_o_shop")
DEV_REPO = "broken_shop"

RIGHT, DEFENSIBLE, WRONG = "right", "defensible", "wrong"
CURATED = "curated"

# The launch verdicts, in Agent 5's own words, so a change of wording there cannot silently switch the measure off.
ALL_CLEAR = NO_MAJOR_ISSUES
NOT_ALL_CLEAR = (NOT_READY, REVIEW)


# ---------------------------------------------------------------------------
# Reading what was written
# ---------------------------------------------------------------------------

def labels_for(name: str) -> dict[str, dict[tuple, str]]:
    """{finding_ref: {(doc, article, paragraph): right | defensible}} from the signed labels."""
    signed = json.loads((LABELS / f"{name}.json").read_text(encoding="utf-8"))
    found = {}
    for point in signed["points"]:
        by_citation = {}
        for mark in (RIGHT, DEFENSIBLE):
            for entry in point.get(mark, []) or []:
                by_citation[(entry["doc"], entry["article"], entry.get("paragraph"))] = mark
        found[point["finding_ref"]] = by_citation
    return found


def mark_of(by_citation: dict, citation: dict) -> str:
    """A label matches on the paragraph, or on the article when the label named no paragraph.

    The labels were written at whichever grain the duty sits at: some name LAW 13 whole, some name IR 11(1). An
    article marked whole marks every paragraph of it, which is how Agent 3's own scorer reads them.
    """
    exact = (citation["doc"], citation["article"], citation.get("paragraph"))
    whole = (citation["doc"], citation["article"], None)
    return by_citation.get(exact) or by_citation.get(whole) or WRONG


def curated_points(state: dict) -> set[str]:
    """Points that were looked up rather than searched. Nothing ranked them and nothing labelled them, so Agent 3's
    rule applies here too: they are never scored for retrieval quality."""
    return {point["finding_ref"] for point in state["legal_points"]
            if point.get("query_builder") == CURATED}


def findings_of(state: dict) -> dict[str, dict]:
    return {finding["finding_ref"]: finding for finding in state["findings"]}


# ---------------------------------------------------------------------------
# 1. Launch-verdict stability
# ---------------------------------------------------------------------------

def verdict_stability(runs: list[dict], keyed: str) -> dict:
    """How many of these runs of one repo gave it the launch verdict the key expects."""
    said = [run["verdict"] for run in runs]
    return {"keyed": keyed, "matched": said.count(keyed), "of": len(said),
            "seen": {verdict: said.count(verdict) for verdict in sorted(set(said))}}


def false_all_clear(runs: list[dict], keyed: str) -> dict:
    """Every run of one repo that said "No major issues found" where the key says the founder is not fine.

    Counted on its own because nothing else sees it. ``accuracy`` counts a point, and an ``unclear`` where the key
    says ``violated`` is the cautious answer on that point, so it is neither dangerous direction; but a run made of
    such points still ends in "No major issues found", which is the first line a founder reads. ``runs`` holds the
    run numbers, counted from 1, so a report can name them.

    Where the key itself says "No major issues found" a false all-clear cannot occur, and ``possible`` says so. Such a
    repo is no evidence either way, and a report must never print it as a pass.
    """
    possible = keyed in NOT_ALL_CLEAR
    hits = [number for number, run in enumerate(runs, start=1) if possible and run.get("verdict") == ALL_CLEAR]
    return {"keyed": keyed, "possible": possible, "runs": hits, "of": len(runs)}


def false_all_clear_line(found: dict) -> str:
    """What a report prints for one repo's false all-clears: a count and the runs, or why it cannot occur."""
    if not found["possible"]:
        return "cannot occur here: the key itself says all clear, so this repo is no evidence either way"
    hits = found["runs"]
    return f"{len(hits)}/{found['of']}" + (f"  — run {', '.join(map(str, hits))}" if hits else "   ✓")


# ---------------------------------------------------------------------------
# 2. Per-point flips
# ---------------------------------------------------------------------------

def flips(runs: list[dict]) -> list[dict]:
    """Every point whose verdict, severity or no_articles status was not the same in all runs."""
    seen: dict[str, list[tuple]] = {}
    for run in runs:
        for ref, finding in findings_of(run).items():
            seen.setdefault(ref, []).append(
                (finding["verdict"], finding["severity"], finding["status"] == "no_articles"))
    moved = []
    for ref, states in seen.items():
        if len(set(states)) > 1 or len(states) != len(runs):
            counted: dict[tuple, int] = {}
            for state in states:
                counted[state] = counted.get(state, 0) + 1
            moved.append({"finding_ref": ref, "runs": len(states),
                          "seen": [{"verdict": v, "severity": s, "no_articles": empty, "times": times}
                                   for (v, s, empty), times in sorted(counted.items(), key=lambda p: -p[1])]})
    return sorted(moved, key=lambda entry: entry["finding_ref"])


# ---------------------------------------------------------------------------
# 3. Verdict accuracy against the signed key
# ---------------------------------------------------------------------------

def accuracy(run: dict, keyed: dict[str, dict]) -> dict:
    """One run against the key: exact matches, verdict-only matches, and the two directions that must be zero."""
    found = findings_of(run)
    both = verdict_only = severity_only = scored = 0
    said_met_but_violated, said_violated_but_met = [], []
    for ref, want in keyed.items():
        finding = found.get(ref)
        if finding is None:
            continue
        scored += 1
        same_verdict = finding["verdict"] == want["verdict"]
        same_severity = finding["severity"] == want["severity"]
        both += same_verdict and same_severity
        verdict_only += same_verdict
        severity_only += same_severity
        if want["verdict"] == "violated" and finding["verdict"] == "satisfied":
            said_met_but_violated.append(ref)
        if want["verdict"] == "satisfied" and finding["verdict"] == "violated":
            said_violated_but_met.append(ref)
    return {"points": scored, "exact": both, "verdict": verdict_only, "severity": severity_only,
            "satisfied_where_key_says_violated": said_met_but_violated,
            "violated_where_key_says_satisfied": said_violated_but_met}


# ---------------------------------------------------------------------------
# 4. The relevance gate, against the signed Agent 3 labels
# ---------------------------------------------------------------------------

def gate(run: dict, labelled: dict[str, dict], skip: set[str]) -> dict:
    """What the gate kept and dropped of what Agent 3 delivered, marked against the labels.

    Only articles Agent 3 delivered for that point are counted: an article a rescue found was never part of what
    the gate was asked to judge, and one looked up by a rule was never ranked. Curated points are skipped whole.
    """
    delivered_by_point: dict[str, set] = {}
    citation_of: dict[str, dict] = {}
    for match in run["legal_matches"]:
        if match["finding_ref"] in skip:
            continue
        delivered_by_point.setdefault(match["finding_ref"], set()).add(match["id"])
        citation_of[match["id"]] = match["citation"]

    counts = {place: {RIGHT: 0, DEFENSIBLE: 0, WRONG: 0} for place in ("delivered", "kept", "dropped")}
    for ref, ids in delivered_by_point.items():
        marks = labelled.get(ref, {})
        finding = findings_of(run).get(ref, {})
        kept = {article["match_id"] for article in finding.get("articles", [])} & ids
        dropped = {article["match_id"] for article in finding.get("articles_dropped", [])} & ids
        for match_id in ids:
            mark = mark_of(marks, citation_of[match_id])
            counts["delivered"][mark] += 1
            if match_id in kept:
                counts["kept"][mark] += 1
            elif match_id in dropped:
                counts["dropped"][mark] += 1
    return counts


def gate_rates(counts: dict) -> dict:
    """The four numbers the target is set on, from the counts, with a None where the denominator is zero."""
    kept, delivered, dropped = counts["kept"], counts["delivered"], counts["dropped"]
    kept_total = sum(kept.values())
    return {
        "lenient_precision": _share(kept[RIGHT] + kept[DEFENSIBLE], kept_total),
        "strict_precision": _share(kept[RIGHT], kept_total),
        "strict_recall": _share(kept[RIGHT], delivered[RIGHT]),
        "wrong_drop_rate": _share(dropped[WRONG], delivered[WRONG]),
        "kept": kept_total, "delivered": sum(delivered.values()),
    }


def _share(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


# ---------------------------------------------------------------------------
# 5. The re-search loop
# ---------------------------------------------------------------------------

def rescues(runs: list[dict], labelled: dict[str, dict]) -> dict:
    """Every article a rescue added, marked, pooled over these runs, with what the loop cost."""
    added, retried, rescued, attempts, refused = [], 0, 0, 0, []
    for run in runs:
        counted = run["judge_status"]["searches"]
        retried += counted["points_retried"]
        rescued += counted["points_rescued"]
        attempts += counted["attempts"]
        refused += [record["refused"] for record in run["judge_searches"] if record["refused"]]
        for finding in run["findings"]:
            if not (finding["searched_again"] and finding["articles"]):
                continue
            for article in finding["articles"]:
                added.append({"finding_ref": finding["finding_ref"], "display": article["display"],
                              "mark": mark_of(labelled.get(finding["finding_ref"], {}), article["citation"])})
    marks = {mark: sum(1 for entry in added if entry["mark"] == mark) for mark in (RIGHT, DEFENSIBLE, WRONG)}
    return {"points_retried": retried, "points_rescued": rescued, "attempts": attempts,
            "refused": refused, "added": added, "marks": marks}


# ---------------------------------------------------------------------------
# 6. Over-caution: the key says satisfied, a run says unclear
# ---------------------------------------------------------------------------

def over_caution(runs: list[dict], keyed: dict[str, dict]) -> list[dict]:
    """Every point the key calls satisfied that a run called unclear, how often, and the reasons given."""
    found: dict[str, dict] = {}
    for run in runs:
        for ref, finding in findings_of(run).items():
            want = keyed.get(ref)
            if not want or want["verdict"] != "satisfied":
                continue
            entry = found.setdefault(ref, {"finding_ref": ref, "unclear_in": 0, "of": 0, "reasons": []})
            entry["of"] += 1
            if finding["verdict"] == "unclear":
                entry["unclear_in"] += 1
                for reason in finding["unclear_because"]:
                    if reason not in entry["reasons"]:
                        entry["reasons"].append(reason)
    return [entry for entry in found.values() if entry["unclear_in"]]


# ---------------------------------------------------------------------------
# Spreads
# ---------------------------------------------------------------------------

def spread(values: list) -> dict:
    """Mean and range of a list of numbers, ignoring the Nones a zero denominator gives."""
    numbers = [value for value in values if value is not None]
    if not numbers:
        return {"mean": None, "low": None, "high": None, "n": 0}
    return {"mean": round(sum(numbers) / len(numbers), 1), "low": min(numbers), "high": max(numbers),
            "n": len(numbers)}
