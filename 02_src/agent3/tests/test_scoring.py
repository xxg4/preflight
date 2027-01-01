"""rag/scoring.py: the marking rules that decide every number.

The guide is `evaluation/agent3/MARKING_GUIDE.md`; these pin the four cases it settles, because a marking rule
that drifts moves the score with no change to the system.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag.findings import Finding                                              # noqa: E402
from rag.query_builder import RuleBasedQueryBuilder                           # noqa: E402
from rag.scoring import (                                                     # noqa: E402
    DEFENSIBLE,
    RIGHT,
    WRONG,
    Article,
    CacheMiss,
    CacheOnlyBuilder,
    Label,
    load_labels,
    overall,
    score_partners,
    score_point,
    score_state,
    summarise,
)


def label(**kwargs) -> Label:
    return Label("x at a.py:1", **kwargs)


def article(doc="LAW", number=13, paragraph=None, rank=1, score=0.04, related=()):
    return {"id": f"m{doc}{number}{paragraph}", "finding_ref": "x at a.py:1", "rank": rank,
            "citation": {"doc": doc, "article": number, "paragraph": paragraph},
            "relevance_score": score, "related": list(related)}


# --------------------------------------------------------------------------
# The three marks
# --------------------------------------------------------------------------

def test_an_article_on_the_right_list_is_right():
    marked = label(right=[{"doc": "LAW", "article": 13, "why": "the duty to inform"}])

    assert marked.mark(Article("LAW", 13)) == RIGHT
    assert marked.mark(Article("LAW", 13, 1)) == RIGHT, "no paragraph named means the whole article"


def test_the_named_paragraph_is_right_and_a_sibling_is_defensible():
    """The guide: right article, wrong sub-duty. The harness works it out; no marker lists paragraphs."""
    marked = label(right=[{"doc": "LAW", "article": 13, "paragraph": 1, "why": "the legal basis"}])

    assert marked.mark(Article("LAW", 13, 1)) == RIGHT
    assert marked.mark(Article("LAW", 13, 4)) == DEFENSIBLE
    assert marked.mark(Article("LAW", 13, None)) == DEFENSIBLE, "the lead-in, when a paragraph was named"


def test_an_article_on_the_defensible_list_is_defensible():
    marked = label(defensible=[{"doc": "IR", "article": 8, "why": "destruction, not collection"}])

    assert marked.mark(Article("IR", 8, 1)) == DEFENSIBLE


def test_anything_else_is_wrong():
    assert label(right=[{"doc": "LAW", "article": 13, "why": "x"}]).mark(Article("LAW", 27, 3)) == WRONG


# --------------------------------------------------------------------------
# The settled case: penalties
# --------------------------------------------------------------------------

@pytest.mark.parametrize("number", [35, 36, 38])
def test_a_penalty_article_is_wrong_even_if_someone_labelled_it_right(number):
    """A penalty is the consequence of a breach, never the duty a point is checked against."""
    marked = label(right=[{"doc": "LAW", "article": number, "why": "a marker's mistake"}])

    assert marked.mark(Article("LAW", number, 1)) == WRONG


def test_penalties_are_counted_again_on_their_own_line():
    """True but unhelpful here, so it must not hide among misleading matches like IR 30."""
    scored = score_point(label(), [article("LAW", 36, 1), article("IR", 30, None, rank=2)])

    assert scored["wrong"] == 2
    assert scored["penalty"] == 1, "one of the two wrongs is a penalty, and says so"


# --------------------------------------------------------------------------
# Hit rate, precision, rank
# --------------------------------------------------------------------------

def test_a_point_is_a_hit_only_when_something_is_right_and_lenient_counts_defensible():
    marked = label(right=[{"doc": "LAW", "article": 13, "why": "x"}],
                   defensible=[{"doc": "IR", "article": 8, "why": "y"}])

    only_defensible = score_point(marked, [article("IR", 8, 1)])
    with_right = score_point(marked, [article("IR", 8, 1), article("LAW", 13, None, rank=2)])

    assert only_defensible["hit_strict"] is False and only_defensible["hit_lenient"] is True
    assert with_right["hit_strict"] is True and with_right["first_right"] == 2


def test_precision_divides_by_everything_delivered():
    marked = label(right=[{"doc": "LAW", "article": 13, "why": "x"}])
    delivered = [article("LAW", 13, None), article("IR", 30, None, rank=2),
                 article("LAW", 27, 3, rank=3)]

    totals = summarise([score_point(marked, delivered)])

    assert totals["delivered"] == 3 and totals["right"] == 1
    assert totals["precision_strict"] == pytest.approx(1 / 3)
    assert totals["hit_rate_strict"] == 1.0
    assert totals["median_first_right"] == 1


def test_a_point_with_no_right_article_is_named():
    totals = summarise([score_point(label(), [article("IR", 30, None)])])

    assert totals["hit_rate_strict"] == 0.0
    assert totals["points_with_no_right_article"] == ["x at a.py:1"]


# --------------------------------------------------------------------------
# Partners are counted apart
# --------------------------------------------------------------------------

def test_cross_references_are_scored_apart_from_the_matched_paragraphs():
    """Folding them in is what turned "a relevant article in the top 5" into a window of twenty."""
    marked = label(right=[{"doc": "IR", "article": 4, "why": "the duty in detail"}])
    partner = {"doc": "IR", "article": 4, "display": "d", "title": "t", "source": "cross_ref",
               "paragraphs": [{"paragraph": 1, "text": "..."}, {"paragraph": 2, "text": "..."}]}
    matches = [article("LAW", 27, 3, related=[partner])]

    own = score_point(marked, matches)
    theirs = score_partners(marked, matches)

    assert own["right"] == 0 and own["delivered"] == 1, "the match itself is wrong, and alone"
    assert theirs["right"] == 2 and theirs["delivered"] == 2


def test_a_partner_repeated_under_several_matches_is_counted_once():
    marked = label(right=[{"doc": "IR", "article": 4, "why": "x"}])
    partner = {"doc": "IR", "article": 4, "display": "d", "title": "t", "source": "cross_ref",
               "paragraphs": [{"paragraph": 1, "text": "..."}]}

    theirs = score_partners(marked, [article("LAW", 13, related=[partner]),
                                     article("LAW", 10, rank=2, related=[partner])])

    assert theirs["delivered"] == 1


# --------------------------------------------------------------------------
# A whole state
# --------------------------------------------------------------------------

def a_state(points, matches) -> dict:
    return {"legal_points": points, "legal_matches": matches, "legal_unmatched": [],
            "legal_definitions": [], "legal_retrieval": {"embedding_model": "m"}}


def some_labels(tmp_path, points) -> dict:
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({"repo": "r", "split": "dev", "state": "s.json",
                                "verified_by": ["Mohannad"], "signed_off": "2026-09-21",
                                "points": points}), encoding="utf-8")
    return load_labels(path)


def test_a_curated_point_is_never_scored(tmp_path):
    """Nothing ranked it, so scoring it would measure the hand-written map against itself."""
    state = a_state(
        [{"finding_ref": "x at a.py:1", "query_builder": "openai"},
         {"finding_ref": "legal basis answered: consent", "query_builder": "curated"}],
        [article("LAW", 13), {**article("LAW", 5, 1), "finding_ref": "legal basis answered: consent",
                              "relevance_score": None}])
    labels = some_labels(tmp_path, [{"finding_ref": "x at a.py:1",
                                     "right": [{"doc": "LAW", "article": 13, "why": "x"}]}])

    report = score_state(state, labels)

    assert report["matched_paragraphs"]["points"] == 1, "the searched point only"
    assert report["curated_points_not_scored"] == ["legal basis answered: consent"]


def test_an_unlabelled_point_refuses_rather_than_scoring_zero(tmp_path):
    """Silently scoring it 0 would read as a system failure when it is a missing label."""
    state = a_state([{"finding_ref": "new at b.py:2", "query_builder": "openai"}], [])
    labels = some_labels(tmp_path, [{"finding_ref": "x at a.py:1",
                                     "right": [{"doc": "LAW", "article": 13, "why": "x"}]}])

    with pytest.raises(ValueError, match="have no label"):
        score_state(state, labels)


def test_a_report_carries_the_labels_hash_and_the_settings(tmp_path):
    state = a_state([{"finding_ref": "x at a.py:1", "query_builder": "openai"}], [article()])
    labels = some_labels(tmp_path, [{"finding_ref": "x at a.py:1",
                                     "right": [{"doc": "LAW", "article": 13, "why": "x"}]}])

    report = score_state(state, labels, {"ablation": "baseline"})

    assert len(report["labels_sha256"]) == 64
    assert report["settings"]["ablation"] == "baseline"
    assert "scopes" in report["settings"] and "defaults_at_import" in report["settings"]


def test_pooling_weights_points_not_repos(tmp_path):
    reports = [{"repo": "a", "per_point": [score_point(label(right=[{"doc": "LAW", "article": 13,
                                                                     "why": "x"}]), [article()])]},
               {"repo": "b", "per_point": [score_point(label(), [article("IR", 30)])] * 3}]

    pooled = overall(reports)

    assert pooled["points"] == 4 and pooled["hit_rate_strict"] == pytest.approx(0.25)


# --------------------------------------------------------------------------
# Labels a scoring run may use at all
# --------------------------------------------------------------------------

def test_labels_that_are_not_signed_off_cannot_score(tmp_path):
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({"repo": "r", "split": "dev", "state": "s.json",
                                "verified_by": [], "signed_off": "", "points": []}), encoding="utf-8")

    with pytest.raises(ValueError, match="no verified_by"):
        load_labels(path)


def test_a_label_with_no_reason_is_refused(tmp_path):
    """A mark with no reason is not a mark, so two markers cannot be compared on it."""
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({"repo": "r", "split": "dev", "state": "s.json",
                                "verified_by": ["Mohannad"], "signed_off": "2026-09-21",
                                "points": [{"finding_ref": "x", "right": [{"doc": "LAW", "article": 5}]}]}),
                    encoding="utf-8")

    with pytest.raises(ValueError, match="has no reason"):
        load_labels(path)


# --------------------------------------------------------------------------
# Scoring never calls the model
# --------------------------------------------------------------------------

def test_scoring_refuses_a_query_it_has_not_cached():
    """A run that quietly asked would write a new query, and the next run would score differently."""
    class NothingCached(RuleBasedQueryBuilder):
        reports_as = "openai"

        def cached(self, finding):
            return None

    with pytest.raises(CacheMiss, match="--warm-cache"):
        CacheOnlyBuilder(NothingCached()).build_reporting(
            Finding("x at a.py:1", "personal_data_field", "identifier"))


def test_the_templates_need_no_cache():
    """They are deterministic, so there is nothing to pin."""
    queries, source = CacheOnlyBuilder(RuleBasedQueryBuilder()).build_reporting(
        Finding("x at a.py:1", "personal_data_field", "identifier"))

    assert queries and source == "rules"
