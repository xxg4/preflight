"""Retrieval metrics and the evaluation set (tests/eval_set.json).

Scoring is at ARTICLE level: a ranking of chunks is collapsed to a ranking of
(doc, article), each article kept at its best rank, before anything is counted.
Several paragraphs of the same article therefore count once.

Only items marked "verified": true count, unless include_unverified is asked for
(a preview while the expected articles are still being checked against the PDFs).
"""

from __future__ import annotations

import json
from pathlib import Path
from statistics import mean
from typing import Callable, Iterable, Sequence

from rag.corpus import ROOT, articles_by_key
from rag.glossary import GLOSSARY_ARTICLE

EVAL_SET_PATH = ROOT / "tests" / "eval_set.json"
SPLITS = ("dev", "test")
KS = (3, 5, 10)          # recall@k and precision@k
HIT_KS = (1, 3, 5)       # hit@k

Article = tuple[str, int]


# --------------------------------------------------------------------------
# Evaluation set
# --------------------------------------------------------------------------

def load_eval_set(path: Path = EVAL_SET_PATH, include_unverified: bool = False) -> list[dict]:
    """Items of the evaluation set, checked; expected articles come back as (doc, article) tuples."""
    items = json.loads(Path(path).read_text(encoding="utf-8"))["items"]
    known = articles_by_key()
    problems, seen = [], set()
    for item in items:
        where = item.get("id", "?")
        if where in seen:
            problems.append(f"{where}: id used twice")
        seen.add(where)
        if item.get("split") not in SPLITS:
            problems.append(f"{where}: split must be one of {SPLITS}")
        if not isinstance(item.get("verified"), bool):
            problems.append(f"{where}: verified must be true or false")
        if not str(item.get("query", "")).strip():
            problems.append(f"{where}: empty query")
        expected = [tuple(pair) for pair in item.get("expected", [])]
        if not expected:
            problems.append(f"{where}: no expected articles")
        if len(set(expected)) != len(expected):
            problems.append(f"{where}: an expected article is listed twice")
        for doc, article in expected:
            if article == GLOSSARY_ARTICLE:
                problems.append(f"{where}: {doc} {article} is the glossary and is never retrieved")
            elif (doc, article) not in known:
                problems.append(f"{where}: {doc} {article} is not in data/chunks.jsonl")
        item["expected"] = expected
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return [item for item in items if include_unverified or item["verified"]]


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def article_of(chunk_id: str) -> Article:
    """"IR_26_6" -> ("IR", 26)."""
    doc, article, _ = chunk_id.rsplit("_", 2)
    return doc, int(article)


def collapse_to_articles(chunk_ids: Iterable[str]) -> list[Article]:
    """Chunk ranking -> article ranking, each article at the rank of its best paragraph."""
    ranking: list[Article] = []
    for chunk_id in chunk_ids:
        article = article_of(chunk_id)
        if article not in ranking:
            ranking.append(article)
    return ranking


def expand_ranking(ranking: Sequence[Article], partners: Callable[[str, int], list[Article]]) -> list[Article]:
    """Each article followed by its cross-reference partners that aren't listed yet (one hop)."""
    expanded: list[Article] = []
    for article in ranking:
        for item in (article, *partners(*article)):
            if item not in expanded:
                expanded.append(item)
    return expanded


def score_query(ranking: Sequence[Article], expected: Sequence[Article],
                partners: Callable[[str, int], list[Article]] | None = None) -> dict[str, float]:
    """Scores for one query. ranking is article level, best first.

    With partners (e.g. rag.cross_refs.get_related), "@k" means the top k search results
    plus their partners: recall and hit count the partners too, precision divides by the
    number of articles actually returned, and returned@k says how many that was.
    """
    expected = set(expected)

    def returned(k: int) -> list[Article]:
        return expand_ranking(ranking[:k], partners) if partners else list(ranking[:k])

    full = expand_ranking(ranking, partners) if partners else ranking
    first = next((rank for rank, article in enumerate(full, 1) if article in expected), None)
    scores: dict[str, float] = {f"hit@{k}": float(bool(expected & set(returned(k)))) for k in HIT_KS}
    scores["mrr"] = 1 / first if first else 0.0
    for k in KS:
        top = returned(k)
        found = len(expected & set(top))
        scores[f"recall@{k}"] = found / len(expected)
        scores[f"precision@{k}"] = found / max(k, len(top))
        scores[f"found@{k}"] = found
        scores[f"returned@{k}"] = max(k, len(top))
    scores["expected"] = len(expected)
    return scores


def doc_recall(ranking: Sequence[Article], expected: Sequence[Article], doc: str, k: int = 5) -> float | None:
    """recall@k counting only the expected articles of one document (None if the query has none)."""
    wanted = {a for a in expected if a[0] == doc}
    return len(wanted & set(ranking[:k])) / len(wanted) if wanted else None


def doc_scores(ranking: Sequence[Article], expected: Sequence[Article], doc: str, k: int = 5,
               partners: Callable[[str, int], list[Article]] | None = None) -> dict[str, float] | None:
    """recall@k, hit@k and reciprocal rank counting only one document's expected articles.

    None if the query expects nothing from that document. With partners, as in score_query.
    """
    wanted = {a for a in expected if a[0] == doc}
    if not wanted:
        return None
    top = set(expand_ranking(ranking[:k], partners) if partners else ranking[:k])
    full = expand_ranking(ranking, partners) if partners else ranking
    first = next((rank for rank, article in enumerate(full, 1) if article in wanted), None)
    return {"recall": len(wanted & top) / len(wanted), "hit": float(bool(wanted & top)),
            "rr": 1 / first if first else 0.0}


def average(per_query: Sequence[dict[str, float]]) -> dict[str, float]:
    """Mean of every metric; found@k and expected are summed instead (counts of correct answers)."""
    if not per_query:
        return {}
    keys = per_query[0].keys()
    return {key: (sum if key.startswith("found@") or key == "expected" else mean)(q[key] for q in per_query)
            for key in keys}
