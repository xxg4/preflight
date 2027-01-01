"""BM25 keyword search over the chunks, for the hybrid first stage (rag/hybrid.py).

Embeddings match meaning; BM25 matches words. It catches what embeddings blur: exact terms
such as "72 hours", "Credit Data" or "legal guardian". Words are lowercased, common words are
dropped, and a light stemmer folds "processed", "processing" and "processes" together. BM25's
k1 and b are the usual values, not tuned.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache
from typing import Sequence

import numpy as np

from rag.config import DOCUMENT_TEXT
from rag.corpus import load_chunks

K1 = 1.5
B = 0.75

STOPWORDS = frozenset("""
a an and are as at be been being by can do does for from had has have if in into is it its of on or
shall should so such than that the their them then there these they this those to under upon was were
what when where which while who whom will with within without would any all each other may must not no
nor our we us you your he she his her him also both either same own out over about above after again
""".split())

_WORD = re.compile(r"[a-z0-9]+")


def stem(word: str) -> str:
    """A light suffix stripper: consents -> consent, processing -> process, transferred -> transfer."""
    if word.endswith("ies") and len(word) > 5:
        word = word[:-3] + "y"
    elif word.endswith("sses"):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3:
        word = word[:-1]
    for suffix in ("ing", "ed"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[:-len(suffix)]
            if word[-1] == word[-2] and word[-1] not in "lsz":  # transferr -> transfer
                word = word[:-1]
            break
    if word.endswith("e") and len(word) > 4:  # disclose / disclosed -> disclos
        word = word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    return [stem(w) for w in _WORD.findall(text.lower()) if w not in STOPWORDS]


class BM25:
    def __init__(self, ids: Sequence[str], texts: Sequence[str], k1: float = K1, b: float = B):
        self.ids = list(ids)
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(t)) for t in texts]
        self.lengths = np.array([sum(d.values()) for d in self.docs], dtype=float)
        self.avg_length = self.lengths.mean() if len(self.docs) else 0.0
        df = Counter(term for d in self.docs for term in d)
        n = len(self.docs)
        self.idf = {term: math.log(1 + (n - count + 0.5) / (count + 0.5)) for term, count in df.items()}

    def scores(self, query: str) -> np.ndarray:
        result = np.zeros(len(self.docs))
        norm = self.k1 * (1 - self.b + self.b * self.lengths / self.avg_length)
        for term in set(tokenize(query)):
            if term not in self.idf:
                continue
            tf = np.array([d.get(term, 0) for d in self.docs], dtype=float)
            result += self.idf[term] * tf * (self.k1 + 1) / (tf + norm)
        return result

    def search(self, query: str, k: int | None = None) -> list[tuple[str, float]]:
        """Chunks that share at least one word with the query, best first, as (chunk id, BM25 score)."""
        scores = self.scores(query)
        order = [i for i in np.argsort(-scores, kind="stable") if scores[i] > 0][:k]
        return [(self.ids[i], float(scores[i])) for i in order]


@lru_cache(maxsize=None)
def corpus_index(template: str = DOCUMENT_TEXT) -> BM25:
    """BM25 over data/chunks.jsonl, each chunk as the same text the embeddings see."""
    from rag.embeddings import chunk_text
    chunks = load_chunks()
    return BM25([c["id"] for c in chunks], [chunk_text(c, template) for c in chunks])
