"""Reciprocal rank fusion.

Agent 3 always searches twice, by vector and by keyword, and merges the two chunk rankings here:
each chunk scores 1 / (RRF_K + rank) in every ranking it appears in, and the sums are sorted. It
needs no calibration between cosine and BM25 scores, only their ranks.
"""

from __future__ import annotations

from typing import Sequence

from rag.config import RRF_K


def rrf(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal rank fusion of several rankings of ids, best first."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            fused[item] = fused.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(fused.items(), key=lambda pair: -pair[1])
