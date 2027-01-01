"""Scoring Agent 3's own output against hand-written labels.

This is not `rag/evaluation.py`. That one scores a *retriever*: a prose query in, a ranking of
articles out, against `tests/eval_set.json`. It measures the half of Agent 3 that searches, and it
cannot see the scopes, the curated points or the founder's answers, because its items are prose and
Agent 3's input is a state object. It is kept, and its numbers stay comparable to the teammate's.

This module scores what Agent 3 actually delivers: `run_agent3(state)` in, `legal_points` and
`legal_matches` out, against labels written per point by a person. Rules in `evaluation/agent3/MARKING_GUIDE.md`,
which every marker -- model or human -- follows, so two markers' numbers can be compared.

Four things it is careful about, each because the old evaluation was not:

- **Labels are article-level, with an optional on-point paragraph.** The marking guide makes the
  article the unit of judgement: a lead-in alone is the duty, and a different numbered paragraph of
  an article that does apply is a citation in the right place pointing at the wrong sub-duty. That
  is `defensible`, and it is computed here rather than labelled, so a marker never has to enumerate
  paragraphs.
- **Penalty articles are counted twice**: as `wrong`, which is the user's decision, and again on
  their own line, so a true-but-unhelpful LAW 36(1) is not hidden among misleading matches like
  IR 30.
- **Cross-reference partners are scored apart from matched paragraphs.** Folding them together is
  what made the old "a relevant article in the top 5" mean a window of about twenty articles.
- **Curated points are not scored at all.** Nothing ranked them; they come from a hand-verified map,
  so scoring them would measure that map against itself. `tests/test_checklists.py` checks them
  exactly instead.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from rag.config import (
    AGENT3_RERANKER,
    AGENT3_TOP_PARAGRAPHS,
    DOCUMENT_TEXT,
    MIN_RELEVANCE,
)
from rag.query_builder import QueryBuilder, get_builder

ROOT = Path(__file__).resolve().parent.parent
# The signed labels are evaluation evidence, kept in evaluation/agent3/labels/.
LABELS_DIR = ROOT.parent / "evaluation" / "agent3" / "labels"
STATES_DIR = ROOT / "tests" / "fixtures" / "states"

RIGHT, DEFENSIBLE, WRONG = "right", "defensible", "wrong"
MARKS = (RIGHT, DEFENSIBLE, WRONG)

# The consequence of a breach, never the duty a point is checked against
# (evaluation/agent3/MARKING_GUIDE.md). Marked wrong, and counted again on their own line: a
# founder does need to read these, so "unhelpful here" is worth telling apart from "misleading".
PENALTY_ARTICLES = (("LAW", 35), ("LAW", 36), ("LAW", 38))

CURATED = "curated"


class CacheMiss(RuntimeError):
    """A scoring run asked the model for a query it had not cached."""


@dataclass(frozen=True)
class Article:
    """A delivered citation, at the granularity the output carries."""

    doc: str
    article: int
    paragraph: int | None = None

    @property
    def key(self) -> tuple[str, int]:
        return (self.doc, self.article)

    def __str__(self) -> str:
        return f"{self.doc} {self.article}" + (f"({self.paragraph})" if self.paragraph is not None else "")


@dataclass
class Label:
    """What one point should and may be answered with."""

    finding_ref: str
    right: list[dict] = field(default_factory=list)        # {doc, article, paragraph?, why}
    defensible: list[dict] = field(default_factory=list)
    notes: str = ""

    def _index(self, entries: Sequence[dict]) -> dict[tuple[str, int], set[int | None]]:
        """{(doc, article): the paragraphs named, or {None} meaning the article as a whole}."""
        found: dict[tuple[str, int], set[int | None]] = {}
        for entry in entries:
            key = (entry["doc"], int(entry["article"]))
            found.setdefault(key, set()).add(entry.get("paragraph"))
        return found

    def mark(self, delivered: Article) -> str:
        """right, defensible or wrong, by the marking guide."""
        if delivered.key in PENALTY_ARTICLES:
            return WRONG                                   # a penalty is not the duty; see above
        wanted = self._index(self.right)
        if delivered.key in wanted:
            paragraphs = wanted[delivered.key]
            if None in paragraphs or delivered.paragraph in paragraphs:
                return RIGHT
            return DEFENSIBLE                              # right article, wrong sub-duty
        if delivered.key in self._index(self.defensible):
            return DEFENSIBLE
        return WRONG


def is_penalty(delivered: Article) -> bool:
    return delivered.key in PENALTY_ARTICLES


# --------------------------------------------------------------------------
# Reading labels and output
# --------------------------------------------------------------------------

def sha256_of(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_labels(path: str | Path) -> dict:
    """A labels file, checked. Refuses one that is not signed off, so an unsigned draft cannot score.

    The old evaluation set could only ever gain labels, because its review showed the reviewer what
    the system had returned. These carry who signed them and when, and the harness records the file's
    hash with every result, so a label edited after a run is visible in the diff of the numbers.
    """
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    problems = []
    for field_name in ("repo", "split", "state", "verified_by", "signed_off", "points"):
        if not data.get(field_name):
            problems.append(f"no {field_name}")
    if data.get("split") not in ("dev", "test"):
        problems.append("split must be dev or test")
    seen = set()
    for point in data.get("points", []):
        ref = point.get("finding_ref", "?")
        if ref in seen:
            problems.append(f"{ref}: labelled twice")
        seen.add(ref)
        for mark in ("right", "defensible"):
            for entry in point.get(mark, []):
                if not entry.get("why"):
                    problems.append(f"{ref}: {mark} {entry.get('doc')} {entry.get('article')} has no reason")
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    data["labels_sha256"] = sha256_of(path)
    data["labels_path"] = str(path)
    return data


def labels_by_point(data: dict) -> dict[str, Label]:
    return {point["finding_ref"]: Label(point["finding_ref"], point.get("right", []),
                                        point.get("defensible", []), point.get("notes", ""))
            for point in data["points"]}


def delivered_articles(match: dict) -> Article:
    citation = match["citation"]
    return Article(citation["doc"], citation["article"], citation.get("paragraph"))


def partner_articles(match: dict) -> list[Article]:
    """A cross-reference's articles, one per paragraph it carries."""
    return [Article(partner["doc"], partner["article"], paragraph["paragraph"])
            for partner in match.get("related", []) for paragraph in partner["paragraphs"]]


def searched_points(state: dict) -> list[dict]:
    """The points a search answered. Curated points are checked by the checklists, never scored."""
    return [point for point in state["legal_points"] if point["query_builder"] != CURATED]


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def score_point(label: Label, matches: Sequence[dict]) -> dict:
    """One point: every delivered paragraph marked, in rank order."""
    marked = []
    for match in sorted(matches, key=lambda m: m["rank"]):
        article = delivered_articles(match)
        marked.append({"rank": match["rank"], "article": str(article),
                       "mark": label.mark(article), "penalty": is_penalty(article),
                       "score": match["relevance_score"], "id": match["id"]})
    firsts = [entry["rank"] for entry in marked if entry["mark"] == RIGHT]
    lenient = [entry["rank"] for entry in marked if entry["mark"] in (RIGHT, DEFENSIBLE)]
    return {
        "finding_ref": label.finding_ref,
        "delivered": len(marked),
        "right": sum(entry["mark"] == RIGHT for entry in marked),
        "defensible": sum(entry["mark"] == DEFENSIBLE for entry in marked),
        "wrong": sum(entry["mark"] == WRONG for entry in marked),
        "penalty": sum(entry["penalty"] for entry in marked),
        "hit_strict": bool(firsts),
        "hit_lenient": bool(lenient),
        "first_right": min(firsts) if firsts else None,
        "first_lenient": min(lenient) if lenient else None,
        "marks": marked,
    }


def score_partners(label: Label, matches: Sequence[dict]) -> dict:
    """The same marking over the cross-reference partners, kept apart from the matched paragraphs.

    A partner is context for the paragraph it sits under, not an answer to the point, and counting
    it as one is what turned "a relevant article in the top 5" into a window of about twenty.
    """
    seen: set[tuple[str, int, int | None]] = set()
    marked = []
    for match in matches:
        for article in partner_articles(match):
            if (article.doc, article.article, article.paragraph) in seen:
                continue
            seen.add((article.doc, article.article, article.paragraph))
            marked.append({"article": str(article), "mark": label.mark(article),
                           "penalty": is_penalty(article)})
    return {
        "delivered": len(marked),
        "right": sum(entry["mark"] == RIGHT for entry in marked),
        "defensible": sum(entry["mark"] == DEFENSIBLE for entry in marked),
        "wrong": sum(entry["mark"] == WRONG for entry in marked),
        "penalty": sum(entry["penalty"] for entry in marked),
    }


def _ratio(top: int, bottom: int) -> float | None:
    return top / bottom if bottom else None


def summarise(per_point: Sequence[dict]) -> dict:
    """Hit rate, precision and rank, strict and lenient, over one repo's searched points."""
    if not per_point:
        return {}
    delivered = sum(point["delivered"] for point in per_point)
    right = sum(point["right"] for point in per_point)
    defensible = sum(point["defensible"] for point in per_point)
    firsts = [point["first_right"] for point in per_point if point["first_right"]]
    return {
        "points": len(per_point),
        "delivered": delivered,
        "right": right,
        "defensible": defensible,
        "wrong": sum(point["wrong"] for point in per_point),
        "penalty": sum(point["penalty"] for point in per_point),
        "hit_rate_strict": _ratio(sum(point["hit_strict"] for point in per_point), len(per_point)),
        "hit_rate_lenient": _ratio(sum(point["hit_lenient"] for point in per_point), len(per_point)),
        "precision_strict": _ratio(right, delivered),
        "precision_lenient": _ratio(right + defensible, delivered),
        "median_first_right": statistics.median(firsts) if firsts else None,
        "mrr_strict": _ratio(sum(1 / rank for rank in firsts), len(per_point)),
        "points_with_no_right_article": [point["finding_ref"] for point in per_point
                                         if not point["hit_strict"]],
    }


# --------------------------------------------------------------------------
# A run
# --------------------------------------------------------------------------

class CacheOnlyBuilder(QueryBuilder):
    """The cached queries, or a loud failure.

    A scoring run that quietly calls the model writes new queries into the cache, and the next run
    of the same configuration then returns different articles. The numbers would move with no change
    to the system, which is the one thing an evaluation may not do. Building the cache is a separate,
    deliberate step.
    """

    name = "cache-only"

    def __init__(self, inner: QueryBuilder):
        self.inner = inner
        self.reports_as = inner.reports_as

    def build(self, finding) -> list[str]:
        return self.build_reporting(finding)[0]

    def build_reporting(self, finding) -> tuple[list[str], str]:
        ready = getattr(self.inner, "cached", lambda _: None)(finding)
        if ready:
            return list(ready), self.reports_as
        if not hasattr(self.inner, "cached"):        # the templates have nothing to cache
            return self.inner.build_reporting(finding)
        raise CacheMiss(
            f"no cached queries for {getattr(finding, 'finding_ref', finding)!r}. Scoring never "
            f"calls the model: build the cache first with evaluation/agent3/scripts/score.py --warm-cache.")


def settings_used(state: dict, extra: dict | None = None) -> dict:
    """Everything a result has to carry to be reproduced, read from the run that produced it."""
    record = dict(state.get("legal_retrieval", {}))
    used = {key: record.get(key) for key in
            ("embedding_model", "embedding_model_id", "dimension", "index_chunks_hash",
             "index_built", "document_text", "query_model", "query_provider", "query_settings",
             "query_builders", "rrf_k", "vector_top_k", "bm25_top_k", "reranker", "min_relevance",
             "top_paragraphs", "run_date")}
    used["scopes"] = {name: record.get(name) for name in
                      ("cross_border_scope", "authority_scope", "public_entity_scope")}
    used["defaults_at_import"] = {"top_paragraphs": AGENT3_TOP_PARAGRAPHS,
                                  "min_relevance": MIN_RELEVANCE,
                                  "document_text": DOCUMENT_TEXT, "reranker": AGENT3_RERANKER}
    return {**used, **(extra or {})}


def score_state(state: dict, labels: dict, extra_settings: dict | None = None) -> dict:
    """One appended state scored against one repo's labels."""
    wanted = labels_by_point(labels)
    points = searched_points(state)
    unlabelled = [point["finding_ref"] for point in points if point["finding_ref"] not in wanted]
    if unlabelled:
        raise ValueError(f"{labels['repo']}: {len(unlabelled)} point(s) have no label, so they "
                         f"cannot be scored: {', '.join(unlabelled)}")
    by_ref: dict[str, list[dict]] = {}
    for match in state["legal_matches"]:
        by_ref.setdefault(match["finding_ref"], []).append(match)

    per_point, per_partners = [], []
    for point in points:
        label = wanted[point["finding_ref"]]
        matches = by_ref.get(point["finding_ref"], [])
        per_point.append(score_point(label, matches))
        per_partners.append(score_partners(label, matches))

    curated = [point["finding_ref"] for point in state["legal_points"]
               if point["query_builder"] == CURATED]
    return {
        "repo": labels["repo"],
        "split": labels["split"],
        "labels_sha256": labels["labels_sha256"],
        "verified_by": labels["verified_by"],
        "signed_off": labels["signed_off"],
        "matched_paragraphs": summarise(per_point),
        "cross_reference_partners": _partner_totals(per_partners),
        "curated_points_not_scored": curated,
        "settings": settings_used(state, extra_settings),
        "per_point": per_point,
    }


def _partner_totals(rows: Sequence[dict]) -> dict:
    if not rows:
        return {}
    delivered = sum(row["delivered"] for row in rows)
    right = sum(row["right"] for row in rows)
    defensible = sum(row["defensible"] for row in rows)
    return {"delivered": delivered, "right": right, "defensible": defensible,
            "wrong": sum(row["wrong"] for row in rows), "penalty": sum(row["penalty"] for row in rows),
            "precision_strict": _ratio(right, delivered),
            "precision_lenient": _ratio(right + defensible, delivered)}


def overall(reports: Iterable[dict]) -> dict:
    """Every repo's searched points pooled, so one large repo does not decide the headline."""
    reports = list(reports)
    per_point = [point for report in reports for point in report["per_point"]]
    return {"repos": [report["repo"] for report in reports], **summarise(per_point)}


def cached_builder() -> CacheOnlyBuilder:
    """The configured builder, refusing to reach the model."""
    return CacheOnlyBuilder(get_builder())
