"""Tests for rag/bm25.py, rag/hybrid.py and rag/rerank.py.

A fake reranker stands in for the real ones (no API key, no model download).
Needs data/chunks.jsonl. Run: pytest tests/test_hybrid.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag import embeddings, rerank  # noqa: E402
from rag.bm25 import BM25, corpus_index, stem, tokenize  # noqa: E402
from rag.config import RERANKERS, Reranker  # noqa: E402
from rag.hybrid import rrf  # noqa: E402


# --------------------------------------------------------------------------
# BM25
# --------------------------------------------------------------------------

@pytest.mark.parametrize("words, same", [
    (("consent", "consents", "consented"), True),
    (("process", "processed", "processing", "processes"), True),
    (("transfer", "transferred", "transferring", "transfers"), True),
    (("disclose", "disclosed", "discloses"), True),
    (("party", "parties"), True),
    (("consent", "content"), False),
])
def test_stemming_folds_word_forms(words, same):
    assert (len({stem(w) for w in words}) == 1) is same


def test_tokenize_drops_common_words_and_keeps_numbers():
    assert tokenize("The Controller shall notify within 72 hours") == ["controller", "notify", "72", "hour"]


def test_bm25_prefers_the_rare_word_and_skips_unrelated_texts():
    index = BM25(["a", "b", "c"], ["legal guardian consent for a child", "consent consent", "breach notification"])
    results = index.search("guardian consent")
    assert [chunk for chunk, _ in results] == ["a", "b"]  # "c" shares no word, so it isn't returned


def test_bm25_over_the_corpus_finds_the_72_hour_rule():
    top = [chunk for chunk, _ in corpus_index().search("notify the authority within 72 hours", k=3)]
    assert "IR_24_1" in top


# --------------------------------------------------------------------------
# Reciprocal rank fusion
# --------------------------------------------------------------------------

def test_rrf_rewards_items_both_rankings_agree_on():
    fused = rrf([["a", "b", "c"], ["b", "c", "d"]], k=60)
    assert [item for item, _ in fused] == ["b", "c", "a", "d"]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


# --------------------------------------------------------------------------
# Reranking
# --------------------------------------------------------------------------

class FakeReranker:
    """Scores an article by how often the query's first word appears in it."""
    calls: list[int] = []

    def __init__(self, entry):
        self.entry = entry

    def score(self, query, texts):
        FakeReranker.calls.append(len(texts))
        word = query.split()[0].lower()
        return [t.lower().count(word) / 10 for t in texts], 100


FAKE_RERANKER = Reranker(name="fake-reranker", provider="fake", model_id="fake", max_tokens=10_000,
                         price_per_million_tokens=1.0)


@pytest.fixture()
def fake_reranker(monkeypatch, tmp_path):
    monkeypatch.setitem(rerank.BACKENDS, "fake", FakeReranker)
    monkeypatch.setattr(rerank, "_LOADED", {})
    monkeypatch.setattr(rerank, "CACHE_PATH", tmp_path / "rerank.json")
    monkeypatch.setattr(rerank, "RERANKERS", [*RERANKERS, FAKE_RERANKER])
    FakeReranker.calls = []
    return tmp_path / "rerank.json"


def test_article_text_is_the_whole_article_with_its_numbers():
    text = rerank.article_text(("IR", 10))
    assert text.startswith("Implementing Regulation, Article 10: Means of Communication\n")
    assert "E-mail." in text


def test_rerank_orders_by_score_and_caches_each_article(fake_reranker):
    articles = [("LAW", 29), ("IR", 24), ("IR", 11)]
    ranked = rerank.rerank("breach", articles, "fake-reranker", fake_reranker)
    assert ranked[0][0] == ("IR", 24)
    assert [s for _, s in ranked] == sorted((s for _, s in ranked), reverse=True)
    rerank.rerank("breach", articles + [("IR", 12)], "fake-reranker", fake_reranker)
    assert FakeReranker.calls == [3, 1]  # the second call only sends the new article
    stats = rerank.call_stats("fake-reranker", fake_reranker)
    assert stats["usd_per_article"] == pytest.approx(2 * 100 / 1_000_000 / 4)


def test_isaacus_reranker_request_and_response(monkeypatch, tmp_path):
    requests = []

    def post(url, body, key):
        requests.append((url, body, key))
        # Documented shape: results sorted by score, each with the input index.
        return {"results": [{"index": 1, "score": 0.9}, {"index": 0, "score": 0.2}], "usage": {"input_tokens": 400}}

    monkeypatch.setattr(rerank, "post_json", post)
    monkeypatch.setattr(rerank.os, "environ", {"ISAACUS_API_KEY": "i"})
    monkeypatch.setattr(rerank, "load_env", lambda: None)
    monkeypatch.setattr(rerank, "_LOADED", {})
    ranked = rerank.rerank("personal data breach", [("LAW", 29), ("IR", 24)], "kanon-2-reranker",
                           tmp_path / "rerank.json")
    (url, body, key), = requests
    assert url == "https://api.isaacus.com/v1/rerankings" and key == "i"
    assert body["model"] == "kanon-2-reranker" and body["query"] == "personal data breach"
    assert body["texts"] == [rerank.article_text(("LAW", 29)), rerank.article_text(("IR", 24))]
    assert ranked == [(("IR", 24), 0.9), (("LAW", 29), 0.2)]
    assert rerank.call_stats("kanon-2-reranker", tmp_path / "rerank.json")["usd_per_article"] == \
        pytest.approx(400 * 0.35 / 1_000_000 / 2)


def test_isaacus_reranker_needs_its_key(monkeypatch):
    monkeypatch.setattr(rerank.os, "environ", {})
    monkeypatch.setattr(rerank, "load_env", lambda: None)
    monkeypatch.setattr(rerank, "_LOADED", {})
    with pytest.raises(embeddings.ModelUnavailable, match="ISAACUS_API_KEY"):
        rerank.backend(rerank.get_reranker("kanon-2-reranker"))


def test_unknown_reranker_is_an_error():
    with pytest.raises(ValueError, match="unknown reranker"):
        rerank.get_reranker("cohere")
