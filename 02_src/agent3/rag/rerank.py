"""Rerankers: read the finding and each candidate article in full, and score how well they match.

**Deliberately kept, and currently off.** AGENT3_RERANKER is None, so nothing here runs: with no
reranker, relevance_score is the reciprocal rank fusion score, which measures whether two rankings
agree rather than whether an article applies. A reranker is the one known way to lift Agent 3's
precision, so the wiring stays and turning one on is a change to AGENT3_RERANKER, not a rewrite.
What each of the three scored, and how reranking was measured, is in evaluation/agent3/EXPERIMENTS.md.

The first stage (rag/hybrid.py) compares vectors or words of single paragraphs; a reranker
reads the finding and the whole article together, lead-in and list items included, which is
slower but more exact. Rerankers are registered in rag/config.py (RERANKERS):

    isaacus          Kanon 2 Reranker over the Isaacus API (ISAACUS_API_KEY)
    cross_encoder    a sentence-transformers CrossEncoder, run locally
    qwen3_reranker   Qwen3-Reranker, run locally: the chance it answers "yes"

Scores are cached per (reranker, query, article text) in embeddings/rerank_scores.json, so a
rerun costs nothing and an article already scored for a query isn't sent again.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Sequence

import numpy as np

from rag.config import EMBEDDINGS_DIR, RERANKERS, Reranker
from rag.corpus import articles_by_key, display_name
from rag.embeddings import ModelUnavailable, _device, load_env, post_json
from rag.evaluation import Article

CACHE_PATH = EMBEDDINGS_DIR / "rerank_scores.json"


def get_reranker(reranker: str | Reranker) -> Reranker:
    if isinstance(reranker, Reranker):
        return reranker
    for entry in RERANKERS:
        if entry.name == reranker:
            return entry
    raise ValueError(f"unknown reranker {reranker!r}; registered: {[r.name for r in RERANKERS]}")


def article_text(article: Article) -> str:
    """The whole article as the reranker reads it: its name and title, then every paragraph."""
    chunks = articles_by_key()[article]
    title = chunks[0]["title"]
    head = display_name(*article) + (f": {title}" if title else "")
    body = "\n".join((f"{c['paragraph']}- " if c["paragraph"] is not None else "") + c["text"] for c in chunks)
    return f"{head}\n{body}"


# --------------------------------------------------------------------------
# Backends: score(query, texts) -> (scores, billed tokens or None)
# --------------------------------------------------------------------------

class IsaacusReranker:
    url = "https://api.isaacus.com/v1/rerankings"

    def __init__(self, entry: Reranker):
        load_env()
        self.entry = entry
        self.key = os.environ.get(entry.api_key_env or "", "").strip()
        if not self.key:
            raise ModelUnavailable(f"{entry.api_key_env} is not set in .env")

    def score(self, query: str, texts: Sequence[str]) -> tuple[list[float], int | None]:
        data = post_json(self.url, {"model": self.entry.model_id, "query": query, "texts": list(texts)}, self.key)
        scores = [0.0] * len(texts)
        for result in data["results"]:
            scores[result["index"]] = float(result["score"])
        return scores, data.get("usage", {}).get("input_tokens")


class CrossEncoderReranker:
    def __init__(self, entry: Reranker):
        try:
            from sentence_transformers import CrossEncoder
        except ImportError:
            raise ModelUnavailable("sentence-transformers is not installed") from None
        self.entry = entry
        self.net = CrossEncoder(entry.model_id, device=_device(), max_length=entry.max_tokens)

    def score(self, query: str, texts: Sequence[str]) -> tuple[list[float], int | None]:
        scores = self.net.predict([(query, t) for t in texts], batch_size=self.entry.batch_size,
                                  show_progress_bar=False)
        return [float(s) for s in np.asarray(scores).reshape(-1)], None


class Qwen3Reranker:
    """Follows the model card: the model answers "yes" or "no"; the score is P("yes")."""

    prefix = ('<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the '
              'Instruct provided. Note that the answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n')
    suffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"

    def __init__(self, entry: Reranker):
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError:
            raise ModelUnavailable("transformers/torch are not installed") from None
        self.entry, self.torch = entry, torch
        self.tokenizer = AutoTokenizer.from_pretrained(entry.model_id, padding_side="left")
        self.net = AutoModelForCausalLM.from_pretrained(entry.model_id, dtype=torch.float32).to(_device()).eval()
        self.yes = self.tokenizer.convert_tokens_to_ids("yes")
        self.no = self.tokenizer.convert_tokens_to_ids("no")

    def score(self, query: str, texts: Sequence[str]) -> tuple[list[float], int | None]:
        scores = []
        for start in range(0, len(texts), self.entry.batch_size):
            batch = [f"{self.prefix}<Instruct>: {self.entry.instruction}\n<Query>: {query}\n"
                     f"<Document>: {t}{self.suffix}" for t in texts[start:start + self.entry.batch_size]]
            encoded = self.tokenizer(batch, padding=True, truncation=True, max_length=self.entry.max_tokens,
                                     return_tensors="pt").to(self.net.device)
            with self.torch.no_grad():
                logits = self.net(**encoded).logits[:, -1, :]
            pair = self.torch.stack([logits[:, self.no], logits[:, self.yes]], dim=1)
            scores += self.torch.softmax(pair.float(), dim=1)[:, 1].tolist()
        return scores, None


BACKENDS = {"isaacus": IsaacusReranker, "cross_encoder": CrossEncoderReranker, "qwen3_reranker": Qwen3Reranker}
_LOADED: dict[str, object] = {}


def backend(entry: Reranker):
    if entry.name not in _LOADED:
        if entry.provider not in BACKENDS:
            raise ValueError(f"{entry.name}: unknown reranker provider {entry.provider!r}")
        _LOADED[entry.name] = BACKENDS[entry.provider](entry)
    return _LOADED[entry.name]


# --------------------------------------------------------------------------
# Scoring with a cache
# --------------------------------------------------------------------------

def _key(entry: Reranker, query: str, text: str) -> str:
    return hashlib.sha256(json.dumps([entry.provider, entry.model_id, entry.instruction, entry.max_tokens,
                                      query, text]).encode("utf-8")).hexdigest()


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"scores": {}, "calls": []}


def score_passages(query: str, passages: dict, reranker: str | Reranker,
                   path: Path = CACHE_PATH) -> dict:
    """Reranker score of each passage for the query; only uncached passages are sent.

    passages maps any hashable key (an article, a chunk id) to the text the reranker reads, so
    the same cache serves whole articles and single paragraphs.
    """
    entry, path = get_reranker(reranker), Path(path)
    cache = _load(path)
    keys = {key: _key(entry, query, text) for key, text in passages.items()}
    missing = [key for key in passages if keys[key] not in cache["scores"]]
    if missing:
        start = time.perf_counter()
        scores, tokens = backend(entry).score(query, [passages[key] for key in missing])
        cache["calls"].append({"reranker": entry.name, "articles": len(missing),
                               "seconds": round(time.perf_counter() - start, 3),
                               "cost_usd": round((tokens or 0) * entry.price_per_million_tokens / 1_000_000, 6)})
        cache["scores"].update({keys[key]: score for key, score in zip(missing, scores)})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache), encoding="utf-8")
    return {key: cache["scores"][keys[key]] for key in passages}


def score_articles(query: str, articles: Sequence[Article], reranker: str | Reranker,
                   path: Path = CACHE_PATH) -> dict[Article, float]:
    """Reranker score of each article for the query; only uncached articles are sent."""
    return score_passages(query, {article: article_text(article) for article in articles}, reranker, path)


def rerank(query: str, articles: Sequence[Article], reranker: str | Reranker,
           path: Path = CACHE_PATH) -> list[tuple[Article, float]]:
    """The articles reordered by reranker score, best first (ties keep their first-stage order)."""
    scores = score_articles(query, articles, reranker, path)
    return sorted(((a, scores[a]) for a in articles), key=lambda pair: -pair[1])


def call_stats(reranker: str | Reranker, path: Path = CACHE_PATH) -> dict | None:
    """Seconds and USD per article over the uncached calls made so far, for the benchmark report."""
    entry = get_reranker(reranker)
    calls = [c for c in _load(Path(path))["calls"] if c["reranker"] == entry.name]
    articles = sum(c["articles"] for c in calls)
    if not articles:
        return None
    return {"seconds_per_article": sum(c["seconds"] for c in calls) / articles,
            "usd_per_article": sum(c["cost_usd"] for c in calls) / articles}
