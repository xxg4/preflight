"""Tests for rag/embeddings.py, rag/evaluation.py and the eval set.

A fake provider stands in for the real models, so nothing is downloaded and no API key
is needed. Needs data/chunks.jsonl. Run: pytest tests/test_embeddings.py
"""

from __future__ import annotations

import dataclasses
import importlib.util
import io
import json
import sys
import urllib.error
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag import embeddings  # noqa: E402
from rag.config import DEFAULT_EMBEDDING_MODEL, EMBEDDING_MODELS, EmbeddingModel  # noqa: E402
from rag.corpus import articles_by_key, load_chunks  # noqa: E402
from rag.embeddings import (  # noqa: E402
    Backend,
    ModelUnavailable,
    cache_paths,
    chunk_text,
    embed,
    embed_corpus,
    embed_queries,
    validate_registry,
)
from rag.evaluation import (  # noqa: E402
    average,
    collapse_to_articles,
    doc_recall,
    doc_scores,
    load_eval_set,
    score_query,
)


class FakeBackend(Backend):
    """Letter counts as vectors; remembers every text it was asked to embed."""

    exact_tokens = True
    calls: list[tuple[list[str], str]] = []

    def embed(self, texts, mode):
        FakeBackend.calls.append((list(texts), mode))
        return np.array([[t.count(c) + 1 for c in "abcdefghij"] for t in texts], dtype=np.float32), None

    def count_tokens(self, texts):
        return [len(t.split()) for t in texts]


FAKE = EmbeddingModel(name="fake-model", provider="fake", model_id="fake/model", max_tokens=40,
                      query_prefix="query: ", document_prefix="passage: ")

CHUNKS = [
    {"id": "LAW_5_1", "doc": "LAW", "article": 5, "paragraph": 1, "title": "", "text": "consent is required"},
    {"id": "IR_11_1", "doc": "IR", "article": 11, "paragraph": 1, "title": "Consent", "text": "consent conditions"},
]


@pytest.fixture(autouse=True)
def fake_provider(monkeypatch):
    monkeypatch.setitem(embeddings.BACKENDS, "fake", FakeBackend)
    monkeypatch.setattr(embeddings, "_LOADED", {})
    FakeBackend.calls = []


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

def test_registry_is_valid_and_has_the_starting_models():
    validate_registry()
    names = {m.name for m in EMBEDDING_MODELS}
    # One model now. The seven it was benchmarked against are in evaluation/agent3/EXPERIMENTS.md, and their code
    # is at the agent3-experiments tag.
    assert names == {"openai-3-large"}
    assert DEFAULT_EMBEDDING_MODEL in names


@pytest.mark.parametrize("bad, message", [
    ([FAKE, FAKE], "used 2 times"),
    ([EmbeddingModel("x", "nope", "x", 10)], "unknown provider"),
    ([EmbeddingModel("x", "openai", "x", 10)], "needs api_key_env"),
    ([EmbeddingModel("Bad Name", "fake", "x", 10)], "file name"),
])
def test_registry_rejects(bad, message):
    with pytest.raises(ValueError, match=message):
        validate_registry(bad, default=bad[0].name)


def test_every_api_model_names_its_key_and_price():
    for model in EMBEDDING_MODELS:
        if model.is_api:
            assert model.api_key_env and model.price_per_million_tokens > 0


# --------------------------------------------------------------------------
# embed()
# --------------------------------------------------------------------------

def test_embed_applies_the_mode_prefix_and_normalizes():
    vectors = embed(["alpha", "beta"], "query", FAKE)
    assert vectors.dtype == np.float32 and vectors.shape == (2, 10)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)
    embed(["alpha"], "document", FAKE)
    assert FakeBackend.calls == [(["query: alpha", "query: beta"], "query"), (["passage: alpha"], "document")]


def test_embed_rejects_an_unknown_mode():
    with pytest.raises(ValueError, match="mode"):
        embed(["alpha"], "passage", FAKE)


def test_chunk_text_is_title_then_text_and_skips_a_missing_title():
    assert chunk_text(CHUNKS[1], "title") == "Consent\nconsent conditions"
    assert chunk_text(CHUNKS[0], "title") == "consent is required"


def test_document_text_templates():
    law = {"id": "LAW_5_1", "doc": "LAW", "article": 5, "paragraph": 1, "title": "", "text": "T"}
    ir = {"id": "IR_11_0", "doc": "IR", "article": 11, "paragraph": None, "title": "Consent", "text": "T"}
    assert chunk_text(law, "header") == "PDPL Law, Article 5\nT"
    assert chunk_text(ir, "header") == "Implementing Regulation, Article 11: Consent\nT"
    assert chunk_text(law, "header+paragraph") == "PDPL Law, Article 5, Paragraph 1\nT"
    assert chunk_text(ir, "header+paragraph") == "Implementing Regulation, Article 11: Consent\nT"
    # Untitled LAW articles borrow their CROSS_REFS partners' titles; titled ones keep their own.
    assert chunk_text(law, "header+related") == "PDPL Law, Article 5 (related: Consent; Consent withdrawal)\nT"
    assert chunk_text(ir, "header+related") == chunk_text(ir, "header")
    with pytest.raises(ValueError, match="document text"):
        chunk_text(law, "summary")


def test_each_document_text_has_its_own_cache(tmp_path):
    first = embed_corpus(FAKE, CHUNKS, cache_dir=tmp_path, template="title")
    other = embed_corpus(FAKE, CHUNKS, cache_dir=tmp_path, template="header")
    assert not first.from_cache and not other.from_cache
    assert embed_corpus(FAKE, CHUNKS, cache_dir=tmp_path, template="title").from_cache
    assert (tmp_path / "fake-model.npy").is_file() and (tmp_path / "fake-model_doc-header.npy").is_file()


def test_missing_api_key_makes_the_model_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(embeddings.os, "environ", {})
    monkeypatch.setattr(embeddings.load_env, "__defaults__", (tmp_path / "missing.env",))
    with pytest.raises(ModelUnavailable, match="OPENAI_API_KEY"):
        embed(["alpha"], "query", "openai-3-large")


def test_env_file_is_read_without_overriding_the_environment(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text('# keys\nVOYAGE_API_KEY="from-file"\nexport OPENAI_API_KEY=also-file\n', encoding="utf-8")
    monkeypatch.setattr(embeddings.os, "environ", {"OPENAI_API_KEY": "from-shell"})
    embeddings.load_env(env)
    assert embeddings.os.environ["VOYAGE_API_KEY"] == "from-file"
    assert embeddings.os.environ["OPENAI_API_KEY"] == "from-shell"


def test_rate_limits_are_retried(monkeypatch):
    replies = [urllib.error.HTTPError("u", 429, "Too Many Requests", {"Retry-After": "0"}, io.BytesIO(b"slow down")),
               io.BytesIO(b'{"ok": true}')]

    def fake_urlopen(request, timeout):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(embeddings.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(embeddings.time, "sleep", lambda seconds: None)
    with pytest.warns(UserWarning, match="retrying"):
        assert embeddings.post_json("https://example.test", {}, "key") == {"ok": True}


def test_other_http_errors_are_not_retried(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b"bad key"))

    monkeypatch.setattr(embeddings.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(embeddings.EmbeddingError, match="401"):
        embeddings.post_json("https://example.test", {}, "key")


# --------------------------------------------------------------------------
# API providers, with fake responses in each provider's documented shape
# --------------------------------------------------------------------------

def _fake_api(monkeypatch, tmp_path, respond):
    """Route post_json to respond(url, body); every API key is set; returns the list of requests."""
    requests = []

    def post(url, body, key):
        requests.append((url, body, key))
        return respond(url, body)

    monkeypatch.setattr(embeddings, "post_json", post)
    keys = {"VOYAGE_API_KEY": "v", "OPENAI_API_KEY": "o", "ISAACUS_API_KEY": "i"}
    monkeypatch.setattr(embeddings.os, "environ", keys)
    monkeypatch.setattr(embeddings.load_env, "__defaults__", (tmp_path / "missing.env",))
    return requests


def _data_rows(texts):
    """OpenAI's shape: data[] with index, deliberately out of order."""
    rows = [{"object": "embedding", "index": i, "embedding": [float(i + 1), 1.0]} for i in range(len(texts))]
    return list(reversed(rows))


@pytest.mark.parametrize("name, url, key, mode_field", [
    ("openai-3-large", "https://api.openai.com/v1/embeddings", "o", {}),
])
def test_the_openai_backend_request_and_response(monkeypatch, tmp_path, name, url, key, mode_field):
    requests = _fake_api(monkeypatch, tmp_path, lambda u, body: {
        "object": "list", "data": _data_rows(body["input"]), "usage": {"total_tokens": 7}})
    model = embeddings.get_model(name)
    result = embeddings.embed_with_stats(["first", "second"], "query", model)
    (sent_url, body, sent_key), = requests
    assert sent_url == url and sent_key == key
    assert body == {"input": ["first", "second"], "model": model.model_id, **mode_field}
    # Rows come back out of order; vectors must follow the input order.
    assert result.vectors[0] == pytest.approx(np.array([1, 1]) / np.sqrt(2))
    assert result.vectors[1] == pytest.approx(np.array([2, 1]) / np.sqrt(5))
    assert result.tokens == 7 and result.tokens_exact


def test_api_requests_are_split_into_batches(monkeypatch, tmp_path):
    requests = _fake_api(monkeypatch, tmp_path, lambda u, body: {"data": _data_rows(body["input"])})
    small = dataclasses.replace(embeddings.get_model("openai-3-large"), name="openai-small-batch", batch_size=2)
    vectors = embed([f"text {i}" for i in range(5)], "document", small)
    assert [len(body["input"]) for _, body, _ in requests] == [2, 2, 1] and vectors.shape[0] == 5


# --------------------------------------------------------------------------
# Corpus cache
# --------------------------------------------------------------------------

def test_corpus_is_cached_and_reused_until_the_chunks_change(tmp_path):
    # The template is pinned, so the cache names below do not follow DOCUMENT_TEXT in config.py.
    first = embed_corpus(FAKE, CHUNKS, cache_dir=tmp_path, template="title")
    assert not first.from_cache and first.ids == ["LAW_5_1", "IR_11_1"]
    vectors_path, ids_path, meta_path = cache_paths("fake-model", tmp_path)
    assert vectors_path.name == "fake-model.npy" and ids_path.is_file() and meta_path.is_file()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["model_id"] == "fake/model" and meta["dimension"] == 10 and meta["count"] == 2
    assert meta["content_hash"] and meta["date"]

    calls = len(FakeBackend.calls)
    second = embed_corpus(FAKE, CHUNKS, cache_dir=tmp_path, template="title")
    assert second.from_cache and len(FakeBackend.calls) == calls
    assert np.array_equal(first.vectors, second.vectors)

    changed = [CHUNKS[0], {**CHUNKS[1], "text": "consent conditions, amended"}]
    assert not embed_corpus(FAKE, changed, cache_dir=tmp_path, template="title").from_cache


def test_changing_the_model_settings_re_embeds(tmp_path):
    embed_corpus(FAKE, CHUNKS, cache_dir=tmp_path, template="title")
    other_prefix = dataclasses.replace(FAKE, document_prefix="doc: ")
    assert not embed_corpus(other_prefix, CHUNKS, cache_dir=tmp_path, template="title").from_cache


def test_long_chunks_are_counted_and_warned_about(tmp_path):
    long = {**CHUNKS[0], "text": "word " * 60}
    with pytest.warns(UserWarning, match="1 chunk.*cut off: LAW_5_1"):
        result = embed_corpus(FAKE, [long, CHUNKS[1]], cache_dir=tmp_path)
    assert result.meta["truncated_ids"] == ["LAW_5_1"]


def test_article_1_is_never_embedded(tmp_path):
    glossary = {**CHUNKS[0], "id": "LAW_1_0", "article": 1}
    with pytest.raises(AssertionError, match="glossary"):
        embed_corpus(FAKE, [glossary], cache_dir=tmp_path)
    assert FakeBackend.calls == []


def test_queries_are_embedded_one_at_a_time_with_a_latency(tmp_path):
    result = embed_queries({"Q1": "alpha", "Q2": "beta"}, FAKE, cache_dir=tmp_path)
    # A warm-up call, then one call per query.
    assert [texts for texts, _ in FakeBackend.calls] == [["query: alpha"], ["query: alpha"], ["query: beta"]]
    assert result.meta["latency_ms"] is not None and result.ids == ["Q1", "Q2"]
    assert embed_queries({"Q1": "alpha", "Q2": "beta"}, FAKE, cache_dir=tmp_path).from_cache


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def test_paragraphs_of_one_article_collapse_to_its_best_rank():
    ranking = collapse_to_articles(["IR_26_6", "IR_26_0", "LAW_23_1", "IR_26_3", "LAW_5_1"])
    assert ranking == [("IR", 26), ("LAW", 23), ("LAW", 5)]


def test_score_query():
    ranking = [("IR", 26), ("LAW", 23), ("LAW", 5), ("IR", 11), ("IR", 4), ("LAW", 29)]
    s = score_query(ranking, [("LAW", 5), ("LAW", 29)])
    assert s["hit@1"] == 0 and s["hit@3"] == 1 and s["mrr"] == pytest.approx(1 / 3)
    assert s["recall@3"] == 0.5 and s["recall@5"] == 0.5 and s["recall@10"] == 1.0
    assert s["precision@3"] == pytest.approx(1 / 3) and s["precision@5"] == 0.2 and s["precision@10"] == 0.2
    assert s["found@5"] == 1


def test_one_expected_article_caps_precision_at_5_to_0_2():
    s = score_query([("IR", 10), ("LAW", 21)], [("IR", 10)])
    assert s["recall@5"] == 1.0 and s["precision@5"] == 0.2


def test_average_sums_found_counts():
    a = score_query([("IR", 10)], [("IR", 10)])
    b = score_query([("LAW", 2)], [("IR", 10), ("LAW", 21)])
    result = average([a, b])
    assert result["recall@5"] == 0.5 and result["found@5"] == 1 and result["expected"] == 3


def test_doc_scores_count_one_document_only():
    ranking = [("IR", 17), ("LAW", 29), ("LAW", 4), ("TRANSFER", 7)]
    expected = [("LAW", 29), ("TRANSFER", 4), ("TRANSFER", 7)]
    assert doc_scores(ranking, expected, "LAW") == {"recall": 1.0, "hit": 1.0, "rr": 0.5}
    assert doc_scores(ranking, expected, "TRANSFER") == {"recall": 0.5, "hit": 1.0, "rr": 0.25}
    assert doc_scores(ranking, expected, "IR") is None
    assert doc_scores(ranking, expected, "TRANSFER", k=2)["hit"] == 0.0


def test_doc_recall_counts_one_document_only():
    ranking = [("LAW", 29), ("IR", 17)]
    expected = [("LAW", 29), ("TRANSFER", 4), ("TRANSFER", 7)]
    assert doc_recall(ranking, expected, "LAW") == 1.0
    assert doc_recall(ranking, expected, "TRANSFER") == 0.0
    assert doc_recall(ranking, expected, "IR") is None


# --------------------------------------------------------------------------
# Eval set
# --------------------------------------------------------------------------

def test_eval_set_is_well_formed():
    items = load_eval_set(include_unverified=True)
    assert 30 <= len(items) <= 50
    known = articles_by_key()
    for item in items:
        assert all(pair in known and pair[1] != 1 for pair in item["expected"])
    test_share = sum(i["split"] == "test" for i in items) / len(items)
    assert 0.25 <= test_share <= 0.35
    for doc in ("LAW", "IR", "TRANSFER"):
        for split in ("dev", "test"):
            assert any(i["split"] == split and any(a[0] == doc for a in i["expected"]) for i in items), (doc, split)


def test_only_verified_items_count_by_default():
    everything = load_eval_set(include_unverified=True)
    assert [i["id"] for i in load_eval_set()] == [i["id"] for i in everything if i["verified"]]


def test_eval_set_rejects_glossary_and_unknown_articles(tmp_path):
    for expected, message in (([["LAW", 1]], "glossary"), ([["IR", 99]], "not in data/chunks.jsonl")):
        path = tmp_path / "eval.json"
        path.write_text(json.dumps({"items": [{"id": "X", "split": "dev", "verified": True, "query": "q",
                                               "expected": expected}]}), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            load_eval_set(path)


# --------------------------------------------------------------------------
# Benchmark decisions
# --------------------------------------------------------------------------

if __name__ == "__main__":
    # Running this file directly (an editor's Run button) hands it to pytest.
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))


# --------------------------------------------------------------------------
# A reply that isn't JSON, a retry that succeeds, and a spent quota
# --------------------------------------------------------------------------

SPENT = json.dumps({"error": {"message": "You exceeded your current quota.", "type": "insufficient_quota",
                              "param": None, "code": "insufficient_quota"}}).encode()


def answering(monkeypatch, *replies):
    """post_json's urlopen answering from a script, the last reply repeating; returns the list of requests made. A
    reply may be a function that makes it, for an HTTP error, whose body a server sends afresh each time."""
    made = []

    def fake_urlopen(request, timeout):
        made.append(request)
        reply = replies[min(len(made), len(replies)) - 1]
        reply = reply() if callable(reply) else reply
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)

    monkeypatch.setattr(embeddings.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(embeddings.time, "sleep", lambda seconds: None)
    return made


def too_many(body: bytes = b"slow down") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("u", 429, "Too Many Requests", {"Retry-After": "0"}, io.BytesIO(body))


def test_a_reply_that_isnt_json_is_retried_like_a_server_error(monkeypatch, caplog):
    """A proxy's error page once raised at the first try and reached the page as an internal error."""
    made = answering(monkeypatch, b"<html>502 Bad Gateway</html>", b'{"ok": true}')

    with pytest.warns(UserWarning, match="retrying"), caplog.at_level("INFO", logger="rag.embeddings"):
        assert embeddings.post_json("https://example.test", {}, "key") == {"ok": True}

    assert len(made) == 2
    assert "https://example.test answered on attempt 2 of 7, after 1 retry" in caplog.text


def test_a_reply_that_is_never_json_is_the_service_not_answering(monkeypatch):
    made = answering(monkeypatch, b"<html>502 Bad Gateway</html>")

    with pytest.warns(UserWarning), pytest.raises(embeddings.EmbeddingError, match="isn't JSON"):
        embeddings.post_json("https://example.test", {}, "key")

    assert len(made) == embeddings.MAX_RETRIES + 1


def test_a_first_try_that_succeeds_logs_nothing(monkeypatch, caplog):
    answering(monkeypatch, b'{"ok": true}')

    with caplog.at_level("INFO", logger="rag.embeddings"):
        embeddings.post_json("https://example.test", {}, "key")

    assert caplog.records == []


def test_a_spent_quota_is_retried_like_any_rate_limit_then_raised_as_no_credit(monkeypatch):
    made = answering(monkeypatch, lambda: too_many(SPENT))

    with pytest.warns(UserWarning), pytest.raises(embeddings.NoCredit, match="no credit left"):
        embeddings.post_json("https://example.test", {}, "key")

    assert len(made) == embeddings.MAX_RETRIES + 1                  # the retry behaviour is left as it was
    assert issubclass(embeddings.NoCredit, embeddings.EmbeddingError)


def test_an_ordinary_rate_limit_that_persists_is_not_called_no_credit(monkeypatch):
    answering(monkeypatch, too_many)

    with pytest.warns(UserWarning), pytest.raises(embeddings.EmbeddingError) as raised:
        embeddings.post_json("https://example.test", {}, "key")

    assert type(raised.value) is embeddings.EmbeddingError and "HTTP 429" in str(raised.value)


@pytest.mark.parametrize("error", [
    pytest.param({"message": "Your project has reached its configured enforced spend limit.",
                  "type": "insufficient_quota", "param": None, "code": "project_spend_limit_exceeded"},
                 id="named-by-its-code"),
    pytest.param({"message": "Your project has reached its configured enforced spend limit.",
                  "type": "project_spend_limit_exceeded", "param": None, "code": None}, id="named-by-its-type"),
])
def test_a_spend_limit_is_retried_like_any_rate_limit_then_named_apart_from_credit(monkeypatch, error):
    """Typed insufficient_quota as well, it is still the spend limit: the account may hold credit."""
    body = json.dumps({"error": error}).encode()
    made = answering(monkeypatch, lambda: too_many(body))

    with pytest.warns(UserWarning), pytest.raises(embeddings.SpendLimitReached) as raised:
        embeddings.post_json("https://example.test", {}, "key")

    assert len(made) == embeddings.MAX_RETRIES + 1
    assert "spending limit" in str(raised.value) and raised.value.said == embeddings.SPEND_LIMIT
    assert issubclass(embeddings.SpendLimitReached, embeddings.CannotSpend)
    assert issubclass(embeddings.CannotSpend, embeddings.EmbeddingError)
