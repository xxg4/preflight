"""Tests for rag/store.py: the FAISS index, its metadata, the filters and get_paragraph.

A fake embedding provider stands in for the real models, so nothing is downloaded and no API
key is needed; the index is built over the real data/chunks.jsonl in a temporary directory.
Run: pytest tests/test_store.py
"""

from __future__ import annotations

import json
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag import embeddings, store  # noqa: E402
from rag.config import EmbeddingModel  # noqa: E402
from rag.corpus import load_chunks  # noqa: E402
from rag.embeddings import Backend, DenseIndex  # noqa: E402
from rag.store import META_FIELDS, Store, check_index, get_paragraph, load_index, matches, save_index  # noqa: E402


class FakeBackend(Backend):
    """A fixed random vector per text: the same text always gets the same one, and no two agree."""

    exact_tokens = True

    def embed(self, texts, mode):
        rows = [np.random.default_rng(zlib.crc32(t.encode("utf-8"))).normal(size=16) for t in texts]
        return np.asarray(rows, dtype=np.float32), None

    def count_tokens(self, texts):
        return [len(t.split()) for t in texts]


FAKE = EmbeddingModel(name="fake-store", provider="fake", model_id="fake/store", max_tokens=10_000)

CHUNKS = [
    {"id": "LAW_5_1", "doc": "LAW", "article": 5, "paragraph": 1, "title": "",
     "kind": "obligation", "text": "consent is required"},
    {"id": "IR_11_1", "doc": "IR", "article": 11, "paragraph": 1, "title": "Consent",
     "kind": "obligation", "text": "consent conditions"},
    {"id": "TRANSFER_3_1", "doc": "TRANSFER", "article": 3, "paragraph": 1, "title": "Adequacy",
     "kind": "authority", "text": "the competent authority decides"},
]


@pytest.fixture(autouse=True)
def fake_provider(monkeypatch):
    monkeypatch.setitem(embeddings.BACKENDS, "fake", FakeBackend)
    monkeypatch.setattr(embeddings, "_LOADED", {})
    monkeypatch.setattr(store, "_STORES", {})


@pytest.fixture()
def built(tmp_path):
    """The real corpus indexed with the fake model: (index, metadata, chunks, dirs)."""
    chunks = list(load_chunks())
    index, metadata = save_index(FAKE, "title", chunks, tmp_path / "index", tmp_path)
    return index, metadata, chunks, tmp_path


def opened(tmp_path) -> Store:
    return Store(FAKE, "title", tmp_path / "index")


# --------------------------------------------------------------------------
# Building and loading
# --------------------------------------------------------------------------

def test_one_vector_per_chunk_and_the_files_are_written(built):
    index, metadata, chunks, tmp_path = built
    assert index.ntotal == len(chunks) == len(metadata) == 241
    assert index.d == 16
    vectors_path, meta_path, info_path = store.index_paths("fake-store", tmp_path / "index")
    assert vectors_path.is_file() and meta_path.is_file()
    info = json.loads(info_path.read_text(encoding="utf-8"))
    assert info["index_type"] == "IndexFlatIP" and info["count"] == 241 and info["dimension"] == 16
    assert info["model_id"] == "fake/store" and info["document_text"] == "title"


def test_row_n_of_the_metadata_is_vector_n(built):
    index, metadata, chunks, tmp_path = built
    assert [row["id"] for row in metadata] == [c["id"] for c in chunks]
    # Searching with a stored vector must return its own row, wherever it sits.
    loaded = opened(tmp_path)
    for position in (0, 97, len(chunks) - 1):
        vector = index.reconstruct(position)
        top = loaded.search(vector, k=1)[0]
        assert top["metadata"]["id"] == chunks[position]["id"]
        assert top["score"] == pytest.approx(1.0, abs=1e-5)


def test_metadata_carries_the_fields_and_the_text(built):
    _, metadata, chunks, _ = built
    row = next(r for r in metadata if r["id"] == "IR_26_6")
    assert set(row) == set(META_FIELDS) | {"text"}
    assert row["doc"] == "IR" and row["article"] == 26 and row["paragraph"] == 6
    assert row["title"] == "Processing Health Data" and row["kind"] == "obligation"
    assert row["text"] == next(c for c in chunks if c["id"] == "IR_26_6")["text"]


def test_load_index_returns_the_same_index_and_metadata(built):
    index, metadata, _, tmp_path = built
    reloaded, rows = load_index(FAKE, "title", tmp_path / "index")
    assert reloaded.ntotal == index.ntotal and reloaded.d == index.d
    assert rows == metadata
    assert np.allclose(reloaded.reconstruct_n(0, 5), index.reconstruct_n(0, 5))


def test_a_missing_index_says_how_to_build_it(tmp_path):
    with pytest.raises(FileNotFoundError, match="python -m rag.store"):
        load_index(FAKE, "title", tmp_path / "index")


@pytest.mark.filterwarnings("ignore:.*built from other chunks")
def test_each_document_text_gets_its_own_index(tmp_path):
    save_index(FAKE, "title", CHUNKS, tmp_path / "index", tmp_path)
    save_index(FAKE, "header", chunks=CHUNKS, index_dir=tmp_path / "index", cache_dir=tmp_path)
    assert (tmp_path / "index" / "fake-store.faiss").is_file()
    assert (tmp_path / "index" / "fake-store_doc-header.faiss").is_file()
    title = load_index(FAKE, "title", tmp_path / "index")[0].reconstruct(0)
    header = load_index(FAKE, "header", tmp_path / "index")[0].reconstruct(0)
    assert not np.allclose(title, header)      # different text embedded, different vector


def test_an_index_built_from_other_chunks_warns(built):
    _, _, _, tmp_path = built
    _, _, info_path = store.index_paths("fake-store", tmp_path / "index")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    info["chunks_hash"] = "0" * 64
    info_path.write_text(json.dumps(info), encoding="utf-8")
    with pytest.warns(UserWarning, match="rebuild it"):
        load_index(FAKE, "title", tmp_path / "index")


# --------------------------------------------------------------------------
# Searching
# --------------------------------------------------------------------------

def test_search_returns_metadata_text_and_score(built):
    index, metadata, chunks, tmp_path = built
    hits = opened(tmp_path).search(index.reconstruct(30), k=3)
    assert len(hits) == 3
    assert set(hits[0]) == {"metadata", "text", "score"}
    assert set(hits[0]["metadata"]) == set(META_FIELDS)
    assert hits[0]["text"] == chunks[30]["text"]
    assert hits[0]["score"] >= hits[1]["score"] >= hits[2]["score"]
    assert all(-1.0001 <= hit["score"] <= 1.0001 for hit in hits)


def test_the_search_is_exact_and_agrees_with_the_numpy_search(built):
    index, _, _, tmp_path = built
    loaded, dense = opened(tmp_path), DenseIndex(FAKE, cache_dir=tmp_path, template="title")
    for position in (3, 64, 150):
        query = index.reconstruct(position) + np.float32(0.05)   # near a chunk, not exactly on it
        faiss_hits = loaded.search(query, k=10)
        numpy_hits = dense.search_vector(embeddings.l2_normalize(query.reshape(1, -1))[0], k=10)
        assert [h["metadata"]["id"] for h in faiss_hits] == [i for i, _ in numpy_hits]
        assert [h["score"] for h in faiss_hits] == pytest.approx([s for _, s in numpy_hits], abs=1e-5)


def test_an_unnormalized_query_still_scores_as_a_cosine(built):
    index, _, _, tmp_path = built
    loaded = opened(tmp_path)
    vector = index.reconstruct(12)
    assert loaded.search(vector * 7.0, k=1)[0]["score"] == pytest.approx(1.0, abs=1e-5)


def test_a_query_of_the_wrong_dimension_is_rejected(built):
    _, _, _, tmp_path = built
    with pytest.raises(ValueError, match="16-dimensional"):
        opened(tmp_path).search(np.zeros(8, dtype=np.float32), k=1)


def test_k_of_zero_or_less_returns_nothing(built):
    index, _, _, tmp_path = built
    loaded, vector = opened(tmp_path), index.reconstruct(0)
    for k in (0, -1, -100):
        assert loaded.search(vector, k=k) == []
        # A filter must not turn "nothing" into the whole filtered corpus.
        assert loaded.search(vector, k=k, filters={"doc": "LAW"}) == []


@pytest.mark.filterwarnings("ignore:.*built from other chunks")
def test_k_larger_than_the_corpus_returns_everything_once(tmp_path):
    index, _ = save_index(FAKE, "title", CHUNKS, tmp_path / "index", tmp_path)
    hits = Store(FAKE, "title", tmp_path / "index").search(index.reconstruct(0), k=50)
    assert [h["metadata"]["id"] for h in hits[:1]] == ["LAW_5_1"]
    assert len(hits) == len(CHUNKS) == len({h["metadata"]["id"] for h in hits})


# --------------------------------------------------------------------------
# Filters (not used by the pipeline yet)
# --------------------------------------------------------------------------

def test_filters_keep_only_the_wanted_doc_or_kind(built):
    index, _, _, tmp_path = built
    loaded = opened(tmp_path)
    query = index.reconstruct(5)
    for filters in ({"doc": "TRANSFER"}, {"doc": ["IR", "TRANSFER"]}, {"kind": "authority"},
                    {"doc": "IR", "kind": ["obligation", "procedural"]}):
        hits = loaded.search(query, k=5, filters=filters)
        assert len(hits) == 5
        assert all(matches(hit["metadata"], filters) for hit in hits)


def test_filtering_happens_after_the_search_and_keeps_the_scores(built):
    index, _, _, tmp_path = built
    loaded = opened(tmp_path)
    query = index.reconstruct(77)
    everything = {h["metadata"]["id"]: h["score"] for h in loaded.search(query, k=loaded.index.ntotal)}
    hits = loaded.search(query, k=4, filters={"doc": "LAW"})
    assert [h["score"] for h in hits] == pytest.approx([everything[h["metadata"]["id"]] for h in hits])
    # The same articles, in the same order, as filtering the full ranking by hand.
    by_hand = [i for i in everything if i.startswith("LAW_")][:4]
    assert [h["metadata"]["id"] for h in hits] == by_hand


def test_an_unknown_filter_field_is_rejected(built):
    _, _, _, tmp_path = built
    with pytest.raises(ValueError, match="filters work on"):
        opened(tmp_path).search(np.ones(16, dtype=np.float32), k=1, filters={"article": 5})


def test_matches_takes_one_value_or_a_list():
    row = {"doc": "IR", "kind": "obligation"}
    assert matches(row, None) and matches(row, {}) and matches(row, {"doc": "IR"})
    assert matches(row, {"doc": ["LAW", "IR"], "kind": "obligation"})
    assert not matches(row, {"doc": "LAW"}) and not matches(row, {"kind": ["authority"]})


# --------------------------------------------------------------------------
# What must stay out of the index
# --------------------------------------------------------------------------

def test_article_1_is_never_indexed(tmp_path):
    glossary = {**CHUNKS[0], "id": "LAW_1_0", "article": 1, "paragraph": None, "kind": "definition"}
    with pytest.raises(AssertionError, match="glossary"):
        save_index(FAKE, chunks=[glossary, *CHUNKS], index_dir=tmp_path / "index", cache_dir=tmp_path)
    assert not (tmp_path / "index").exists()


def test_a_glossary_row_in_the_metadata_is_caught_when_loading(built):
    _, _, _, tmp_path = built
    _, meta_path, _ = store.index_paths("fake-store", tmp_path / "index")
    rows = meta_path.read_text(encoding="utf-8").splitlines()
    rows[0] = json.dumps({"id": "LAW_1_0", "doc": "LAW", "article": 1, "paragraph": None,
                          "title": "Definitions", "kind": "definition", "text": "..."})
    meta_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="glossary"):
        load_index(FAKE, "title", tmp_path / "index")


def test_the_index_holds_the_chunks_and_nothing_else(built):
    _, metadata, chunks, _ = built
    from rag.cross_refs import CROSS_REFS
    assert [row["id"] for row in metadata] == [c["id"] for c in chunks]
    assert CROSS_REFS, "the map should not be empty"       # ... and none of it is in the index:
    assert all(set(row) == set(META_FIELDS) | {"text"} for row in metadata)


# --------------------------------------------------------------------------
# check_index
# --------------------------------------------------------------------------

def test_check_index_passes_on_a_fresh_index(built):
    index, metadata, chunks, _ = built
    lines = check_index(index, metadata, chunks)
    assert any("241 vectors == 241 chunks" in line for line in lines)
    assert any("row N is vector N" in line for line in lines)


@pytest.mark.parametrize("break_it, message", [
    (lambda rows: rows[:-1], "metadata rows"),
    (lambda rows: [rows[1], rows[0], *rows[2:]], "not the chunk ids in the same order"),
    (lambda rows: [rows[0], rows[0], rows[2]], "duplicate ids"),
    (lambda rows: [{**rows[0], "text": "edited"}, *rows[1:]], "text the chunk no longer has"),
])
def test_check_index_catches_metadata_that_does_not_line_up(tmp_path, break_it, message):
    index, metadata = save_index(FAKE, "title", CHUNKS, tmp_path / "index", tmp_path)
    with pytest.raises(ValueError, match=message):
        check_index(index, break_it(metadata), CHUNKS)


def test_check_index_catches_unnormalized_vectors(tmp_path):
    index, metadata = save_index(FAKE, "title", CHUNKS, tmp_path / "index", tmp_path)
    raw = store.build_index(np.array([[3.0, 4.0], [1.0, 0.0], [0.0, 1.0]], dtype=np.float32))
    with pytest.raises(ValueError, match="not normalized"):
        check_index(raw, metadata, CHUNKS)


# --------------------------------------------------------------------------
# get_paragraph
# --------------------------------------------------------------------------

def test_get_paragraph_returns_the_stored_paragraph():
    text = get_paragraph("IR", 26, 6)
    assert text.startswith("Health Data Processing should be limited to the minimum")
    assert text == next(c for c in load_chunks() if c["id"] == "IR_26_6")["text"]


def test_get_paragraph_includes_the_sub_items_of_a_short_list():
    lead_in = get_paragraph("IR", 10, None)
    assert lead_in.startswith("The Controller is required to provide appropriate means")
    assert "1- E-mail." in lead_in and "5- Any other lawful communication mean" in lead_in
    assert get_paragraph("IR", 10, 0) == lead_in
    # The items are not chunks of their own, so asking for one returns the whole lead-in.
    assert get_paragraph("IR", 10, 3) == lead_in


def test_get_paragraph_returns_none_when_there_is_no_such_paragraph():
    assert get_paragraph("IR", 26, 99) is None
    assert get_paragraph("LAW", 999, 1) is None
    assert get_paragraph("NOPE", 5, 1) is None


def test_get_paragraph_does_not_serve_the_glossary():
    # Article 1 is not a chunk: definitions come from rag/glossary.py.
    assert get_paragraph("LAW", 1, None) is None and get_paragraph("IR", 1, 1) is None


def test_the_paragraph_must_be_given():
    # Half the articles have no lead-in, so an omitted paragraph would quietly return None.
    with pytest.raises(TypeError):
        get_paragraph("LAW", 29)


def test_a_list_item_is_found_whichever_marker_the_document_uses(monkeypatch):
    lead_in = {"id": "X_2_0", "doc": "X", "article": 2, "paragraph": None, "title": "T",
               "kind": "obligation", "text": "The means are:\n1. E-mail.\n2) Text messages.\n3- Post."}
    monkeypatch.setattr(store, "articles_by_key", lambda: {("X", 2): (lead_in,)})
    for item in (1, 2, 3):
        assert get_paragraph("X", 2, item) == lead_in["text"]
    assert get_paragraph("X", 2, 4) is None
    # "paragraph (1) of this Article" inside a sentence is not a list marker.
    sentence = {**lead_in, "text": "Subject to paragraph (1) of this Article, the Controller shall."}
    monkeypatch.setattr(store, "articles_by_key", lambda: {("X", 2): (sentence,)})
    assert get_paragraph("X", 2, 1) is None


# --------------------------------------------------------------------------
# get_article
# --------------------------------------------------------------------------

def test_get_article_returns_every_paragraph_in_order_with_its_number():
    chunks = [c for c in load_chunks() if c["doc"] == "LAW" and c["article"] == 29]
    text = store.get_article("LAW", 29)
    assert len(chunks) == 4 and text.count("\n") >= 3
    assert text.startswith("1- ") and "\n2- " in text and "\n4- " in text
    for chunk in chunks:
        assert chunk["text"] in text                      # nothing paraphrased or cut


def test_get_article_keeps_a_lead_in_unnumbered_and_its_items_inside():
    text = store.get_article("IR", 10)
    assert text == get_paragraph("IR", 10, None)          # one chunk, no number added
    assert "1- E-mail." in text


def test_get_article_returns_none_for_an_article_that_is_not_a_chunk():
    assert store.get_article("LAW", 999) is None
    assert store.get_article("LAW", 1) is None            # the glossary is not served here


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
