"""The vector store: one exact FAISS index per embedding model, with the text beside it.

    save_index(model)                       build it from the model's cached vectors, write index/
    load_index(model)                       read it back -> (index, metadata)
    search(query_vector, k, filters)        -> [{"metadata", "text", "score"}]
    get_paragraph(doc, article, paragraph)  -> the paragraph's text, sub-items included
    get_article(doc, article)               -> all of an article's paragraphs as one text

The index is an IndexFlatIP over the L2-normalized vectors of rag/embeddings.py, so the inner
product FAISS returns is the cosine similarity and the search is exact: the corpus is a few
hundred chunks, so there is nothing to approximate and no index to train.

FAISS holds vectors only. Row N of index/<model>_meta.jsonl is vector N and carries the chunk's
id, doc, article, paragraph, title and kind next to its text, so a hit needs no second lookup.
index/<model>.json records what the index was built from.

What is deliberately not in the index: Article 1 of each document (the glossary, see
rag/glossary.py; assert_no_glossary_chunks runs on the chunks and on the metadata) and the
cross-reference map (rag/cross_refs.py), which is followed after the search in rag/retrieval.py.
A search returns only chunks that matched the query.

Run `python -m rag.store` to build the indexes and print the checks.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import numpy as np

from rag.config import DOCUMENT_TEXT, EMBEDDINGS_DIR, ROOT, EmbeddingModel
from rag.corpus import articles_by_key, get_article, load_chunks  # noqa: F401 - get_article is re-exported
from rag.embeddings import (
    EmbeddingError,
    ModelUnavailable,
    chunk_text,
    content_hash,
    corpus_cache_name,
    embed,
    embed_corpus,
    enabled_models,
    get_model,
    l2_normalize,
    load_cached,
)
from rag.glossary import assert_no_glossary_chunks

INDEX_DIR = ROOT / "index"

# What travels with every vector; "text" is the payload kept next to them.
META_FIELDS = ("id", "doc", "article", "paragraph", "title", "kind")
FILTER_FIELDS = ("doc", "kind")
INDEX_TYPE = "IndexFlatIP"


def _faiss():
    try:
        import faiss
    except ImportError:
        raise ModelUnavailable("faiss-cpu is not installed (the repo root's requirements.txt)") from None
    return faiss


def index_name(model: str | EmbeddingModel | None = None, template: str = DOCUMENT_TEXT) -> str:
    """File name of a model's index: the name of its vector cache, so each document text has its own."""
    return corpus_cache_name(get_model(model).name, template)


def index_paths(name: str, index_dir: Path = INDEX_DIR) -> tuple[Path, Path, Path]:
    """(<name>.faiss, <name>_meta.jsonl, <name>.json)."""
    index_dir = Path(index_dir)
    return index_dir / f"{name}.faiss", index_dir / f"{name}_meta.jsonl", index_dir / f"{name}.json"


def chunks_hash(chunks: Sequence[dict], template: str = DOCUMENT_TEXT) -> str:
    """Hash of what was embedded, so a stale index is spotted after data_preparation.py ran again."""
    return content_hash([c["id"] for c in chunks], [chunk_text(c, template) for c in chunks])


# --------------------------------------------------------------------------
# Building
# --------------------------------------------------------------------------

def build_index(vectors: np.ndarray):
    """An exact inner-product index over already normalized vectors (inner product = cosine)."""
    faiss = _faiss()
    vectors = np.ascontiguousarray(np.asarray(vectors, dtype=np.float32))
    if vectors.ndim != 2 or vectors.shape[0] == 0:
        raise ValueError(f"expected a non-empty (count, dimension) array, got {vectors.shape}")
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    return index


def metadata_for(ids: Sequence[str], chunks: Sequence[dict]) -> list[dict]:
    """The metadata rows in vector order: row N describes the chunk that vector N was made from."""
    by_id = {c["id"]: c for c in chunks}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise ValueError(f"{len(missing)} embedded chunk(s) are no longer in data/chunks.jsonl "
                         f"({', '.join(missing[:5])}); rebuild the vectors with --force")
    return [{**{field: by_id[i].get(field) for field in META_FIELDS}, "text": by_id[i]["text"]} for i in ids]


def save_index(model: str | EmbeddingModel | None = None, template: str = DOCUMENT_TEXT,
               chunks: Sequence[dict] | None = None, index_dir: Path = INDEX_DIR,
               cache_dir: Path = EMBEDDINGS_DIR, force: bool = False) -> tuple[object, list[dict]]:
    """Build one model's index from its corpus vectors and write it to index/. Returns (index, metadata).

    The vectors come from the cache in embeddings/; a cold cache (or force) embeds the corpus,
    which needs the model's API key. Raises unless the result passes check_index.
    """
    faiss = _faiss()
    entry = get_model(model)
    chunks = list(load_chunks() if chunks is None else chunks)
    assert_no_glossary_chunks(chunks)
    cached = embed_corpus(entry, chunks, cache_dir=cache_dir, force=force, template=template)
    metadata = metadata_for(cached.ids, chunks)
    assert_no_glossary_chunks(metadata)
    index = build_index(cached.vectors)
    check_index(index, metadata, chunks)

    vectors_path, meta_path, info_path = index_paths(index_name(entry, template), index_dir)
    vectors_path.parent.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(vectors_path))
    with meta_path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in metadata:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    info_path.write_text(json.dumps({
        "model": entry.name,
        "model_id": entry.model_id,
        "provider": entry.provider,
        "index_type": INDEX_TYPE,
        "metric": "inner product on L2-normalized vectors (cosine similarity)",
        "dimension": int(index.d),
        "count": int(index.ntotal),
        "document_text": template,
        "chunks_hash": chunks_hash(chunks, template),
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return index, metadata


def load_index(model: str | EmbeddingModel | None = None, template: str = DOCUMENT_TEXT,
               index_dir: Path = INDEX_DIR) -> tuple[object, list[dict]]:
    """Read a model's index and its metadata from index/. Returns (index, metadata).

    Warns when the index was built from other chunks than the ones in data/chunks.jsonl now.
    """
    faiss = _faiss()
    name = index_name(model, template)
    vectors_path, meta_path, info_path = index_paths(name, index_dir)
    if not (vectors_path.is_file() and meta_path.is_file()):
        raise FileNotFoundError(f"no index for {name} in {index_dir}; build it with "
                                f"python -m rag.store --models {get_model(model).name}")
    index = faiss.read_index(str(vectors_path))
    metadata = [json.loads(line) for line in meta_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if index.ntotal != len(metadata):
        raise ValueError(f"{name}: {index.ntotal} vectors but {len(metadata)} metadata rows in {meta_path.name}")
    assert_no_glossary_chunks(metadata)
    if info_path.is_file():
        info = json.loads(info_path.read_text(encoding="utf-8"))
        try:
            current = chunks_hash(list(load_chunks()), info.get("document_text", template))
        except FileNotFoundError:
            current = info.get("chunks_hash")
        if info.get("chunks_hash") != current:
            warnings.warn(f"{name}: the index was built from other chunks than data/chunks.jsonl has now "
                          f"(built {info.get('date')}); rebuild it with python -m rag.store", stacklevel=2)
    return index, metadata


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

def check_index(index, metadata: Sequence[dict], chunks: Sequence[dict] | None = None) -> list[str]:
    """Raise ValueError unless the index matches the chunks; return the checks that passed.

    Checked: one vector per chunk, row N of the metadata is vector N (searching with a stored
    vector returns its own row), the vectors are normalized, and no Article 1 chunk got in.
    """
    chunks = list(load_chunks() if chunks is None else chunks)
    problems = []
    if index.ntotal != len(metadata):
        problems.append(f"{index.ntotal} vectors but {len(metadata)} metadata rows")
    if index.ntotal != len(chunks):
        problems.append(f"{index.ntotal} vectors but {len(chunks)} chunks")
    ids = [row["id"] for row in metadata]
    if len(set(ids)) != len(ids):
        problems.append("the metadata has duplicate ids")
    if ids != [c["id"] for c in chunks]:
        problems.append("the metadata ids are not the chunk ids in the same order")
    else:
        by_id = {c["id"]: c for c in chunks}
        changed = [row["id"] for row in metadata if row["text"] != by_id[row["id"]]["text"]]
        if changed:
            problems.append(f"{len(changed)} metadata row(s) hold text the chunk no longer has "
                            f"({', '.join(changed[:5])})")
    if problems:
        raise ValueError(f"index check: {'; '.join(problems)}")
    assert_no_glossary_chunks(metadata)

    vectors = index.reconstruct_n(0, index.ntotal)
    drift = float(np.abs(np.linalg.norm(vectors, axis=1) - 1.0).max())
    if drift > 1e-3:
        raise ValueError(f"index check: the vectors are not normalized (norms are off by up to {drift:.4f}), "
                         "so the inner product is not the cosine similarity")
    row = index.ntotal // 2
    scores, positions = index.search(np.ascontiguousarray(vectors[row: row + 1]), 1)
    if int(positions[0][0]) != row or abs(float(scores[0][0]) - 1.0) > 1e-3:
        raise ValueError(f"index check: searching with the vector of row {row} ({ids[row]}) returned row "
                         f"{int(positions[0][0])}; the vectors and the metadata are out of order")
    return [
        f"{index.ntotal} vectors == {len(chunks)} chunks, dimension {index.d}",
        f"row N is vector N (searching with row {row} returns {ids[row]} at score {float(scores[0][0]):.3f})",
        f"the vectors are L2-normalized (largest norm error {drift:.1e}), so a score is a cosine",
        "no Article 1 (glossary) chunk is in the index",
    ]


# --------------------------------------------------------------------------
# Searching
# --------------------------------------------------------------------------

def matches(row: dict, filters: dict | None) -> bool:
    """Does a metadata row pass the filters? {"doc": "LAW", "kind": ["obligation", "authority"]}."""
    for field, wanted in (filters or {}).items():
        if field not in FILTER_FIELDS:
            raise ValueError(f"filters work on {list(FILTER_FIELDS)}, not {field!r}")
        allowed = {wanted} if isinstance(wanted, str) else set(wanted)
        if row.get(field) not in allowed:
            return False
    return True


class Store:
    """A model's loaded FAISS index with its metadata, read from index/ once per run."""

    def __init__(self, model: str | EmbeddingModel | None = None, template: str = DOCUMENT_TEXT,
                 index_dir: Path = INDEX_DIR):
        self.model = get_model(model)
        self.template = template
        self.index_dir = Path(index_dir)
        self.index, self.metadata = load_index(self.model, template, index_dir)

    @property
    def dimension(self) -> int:
        return int(self.index.d)

    def search(self, query_vector: np.ndarray, k: int = 5, filters: dict | None = None) -> list[dict]:
        """The k chunks closest to a query vector, best first.

        Each result is {"metadata": {id, doc, article, paragraph, title, kind}, "text", "score"},
        where score is the cosine similarity (the query is normalized here, as the chunks were).

        filters keeps only results whose doc or kind is among the wanted values; each takes one
        value or a list. They are applied after the search, so the search itself is unchanged:
        with a filter set FAISS ranks the whole corpus (a few hundred vectors, so it costs
        nothing) and the first k rows that pass are returned.

        k of 0 or less asks for nothing and returns nothing, whatever the filters.
        """
        query = np.asarray(query_vector, dtype=np.float32).reshape(1, -1)
        if query.shape[1] != self.index.d:
            raise ValueError(f"{self.model.name} indexes {self.index.d}-dimensional vectors, "
                             f"got {query.shape[1]}")
        if k <= 0:
            return []
        query = np.ascontiguousarray(l2_normalize(query))
        depth = self.index.ntotal if filters else min(k, self.index.ntotal)
        scores, positions = self.index.search(query, depth)
        results = []
        for score, position in zip(scores[0], positions[0]):
            if position < 0:            # FAISS pads with -1 when fewer rows exist than were asked for
                continue
            row = self.metadata[int(position)]
            if not matches(row, filters):
                continue
            results.append({"metadata": {field: row[field] for field in META_FIELDS},
                            "text": row["text"], "score": float(score)})
            if len(results) == k:
                break
        return results

    def search_text(self, query: str, k: int = 5, filters: dict | None = None) -> list[dict]:
        """Embed a query with this store's model and search. Needs the model's API key."""
        return self.search(embed([query], "query", self.model)[0], k, filters)


_STORES: dict[tuple[str, str, Path], Store] = {}


def store(model: str | EmbeddingModel | None = None, template: str = DOCUMENT_TEXT,
          index_dir: Path = INDEX_DIR) -> Store:
    """The loaded store for a model, read from disk once per run."""
    entry = get_model(model)
    key = (entry.name, template, Path(index_dir))
    if key not in _STORES or _STORES[key].model != entry:
        _STORES[key] = Store(entry, template, index_dir)
    return _STORES[key]


def search(query_vector: np.ndarray, k: int = 5, filters: dict | None = None,
           model: str | EmbeddingModel | None = None, template: str = DOCUMENT_TEXT,
           index_dir: Path = INDEX_DIR) -> list[dict]:
    """Search one model's index (the default model's unless told otherwise): see Store.search."""
    return store(model, template, index_dir).search(query_vector, k, filters)


# --------------------------------------------------------------------------
# Reading a paragraph back
# --------------------------------------------------------------------------

def get_paragraph(doc: str, article: int, paragraph: int | None) -> str | None:
    """The text of one paragraph as data_preparation.py stored it, or None if there is no such one.

    The text is whole: a paragraph's sub-items are part of it, and an article whose short list
    items were kept with their lead-in (IR Article 10) comes back complete. paragraph None or 0
    is the article's lead-in (the chunk whose id ends in _0); a number that is only a list item
    inside such a lead-in returns that whole chunk, since the item is not stored on its own.

    paragraph has no default on purpose: about half the articles are split into numbered
    paragraphs only and have no lead-in, so leaving it out would quietly return None for them.
    Pass the paragraph a citation or a search result gives you, or call get_article().
    """
    chunks = articles_by_key().get((doc, int(article)))
    if not chunks:
        return None
    wanted = None if paragraph in (None, 0) else int(paragraph)
    for chunk in chunks:
        if chunk["paragraph"] == wanted:
            return chunk["text"]
    if wanted is not None:
        # The documents number list items "1-", "1." or "1)", depending on the document.
        marker = re.compile(rf"(?m)^{wanted}[-.)]\s")
        for chunk in chunks:
            if chunk["paragraph"] is None and marker.search(chunk["text"]):
                return chunk["text"]
    return None


# get_article lives in rag/corpus.py, which needs nothing but the standard library, and is
# re-exported here so this module's callers and its docstring above are unchanged. Agent 4 cites
# LAW 29 by direct lookup when the cross-border scope fires (EXPECTED.md, For Agent 4's author),
# and importing this module for it would pull numpy, faiss and the embedding stack into
# preflight/, which C4' keeps out of the scanning pipeline. One implementation, two import paths.


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

SAMPLE_QUERY = ("The mobile app sends customer email addresses to an analytics vendor hosted in Ireland, "
                "and users were never asked for consent.")


def buildable(template: str, cache_dir: Path) -> list[EmbeddingModel]:
    """Enabled models whose corpus vectors are already cached: building their index costs nothing."""
    return [m for m in enabled_models() if load_cached(corpus_cache_name(m.name, template), cache_dir)]


def shown(path: Path) -> str:
    path = Path(path)
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


def cached_query(model: EmbeddingModel, cache_dir: Path) -> tuple[str, np.ndarray] | None:
    """A finding's vector from the benchmark's query cache, so a test search needs no API call."""
    cached = load_cached(f"{model.name}_queries", Path(cache_dir))
    if cached is None or not cached.ids:
        return None
    try:
        from rag.evaluation import load_eval_set
        findings = {item["id"]: item["query"] for item in load_eval_set(include_unverified=True)}
    except (FileNotFoundError, ValueError):
        findings = {}
    query_id = cached.ids[0]
    return findings.get(query_id, f"eval finding {query_id}"), cached.vectors[0]


def print_test_search(model: EmbeddingModel, template: str, index_dir: Path, query: str, k: int,
                      doc: str | None = None, kind: str | None = None,
                      cache_dir: Path = EMBEDDINGS_DIR) -> None:
    """Print one real search.

    The query is embedded with the model, which needs its API key; without one (or with an
    empty --query) a finding whose vector the benchmark cached is used instead, so the check
    still runs offline.
    """
    filters = {field: value for field, value in (("doc", doc), ("kind", kind)) if value}
    loaded = Store(model, template, index_dir)
    vector = None
    if query:
        try:
            vector = embed([query], "query", model)[0]
        except (ModelUnavailable, EmbeddingError) as error:
            print(f"      embedding the query failed ({str(error).splitlines()[0][:90]})")
    if vector is None:
        fallback = cached_query(model, cache_dir)
        if fallback is None:
            print("      test search skipped: no cached query vector for this model either")
            return
        query, vector = fallback
        print("      searching with a cached eval finding instead (no API call)")
    results = loaded.search(vector, k, filters or None)
    print(f"  test search: {query[:70]}{'...' if len(query) > 70 else ''}"
          + (f"   filters={filters}" if filters else ""))
    for position, hit in enumerate(results, 1):
        meta = hit["metadata"]
        paragraph = f", Paragraph {meta['paragraph']}" if meta["paragraph"] is not None else ""
        print(f"      {position}. {hit['score']:.3f}  {meta['doc']} Article {meta['article']}{paragraph}"
              f"  {meta['title'] or hit['text'][:45] + '...'}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the FAISS index of every embedding model and check it.")
    parser.add_argument("--models", nargs="+", help="model names (default: every model with cached vectors)")
    parser.add_argument("--template", default=DOCUMENT_TEXT, help=f"document text (default: {DOCUMENT_TEXT})")
    parser.add_argument("--index-dir", type=Path, default=INDEX_DIR)
    parser.add_argument("--cache-dir", type=Path, default=EMBEDDINGS_DIR)
    parser.add_argument("--force", action="store_true", help="re-embed the corpus instead of using the cache")
    parser.add_argument("--query", default=SAMPLE_QUERY,
                        help="the test search's query (empty: use a cached eval finding, no API call)")
    parser.add_argument("-k", type=int, default=5, help="results in the test search (default: 5)")
    parser.add_argument("--doc", help="test search filter: LAW, IR or TRANSFER")
    parser.add_argument("--kind", help="test search filter: obligation, procedural, authority or definition")
    args = parser.parse_args(argv)

    chunks = list(load_chunks())
    models = ([get_model(name) for name in args.models] if args.models
              else buildable(args.template, args.cache_dir) or [get_model()])
    print(f"{len(chunks)} chunks, document text {args.template!r}, index dir {shown(args.index_dir)}\n")

    built = 0
    for model in models:
        print(f"--- {model.name} " + "-" * max(0, 60 - len(model.name)))
        try:
            index, metadata = save_index(model, args.template, chunks, args.index_dir, args.cache_dir, args.force)
        except (ModelUnavailable, FileNotFoundError, ValueError) as error:
            warnings.warn(f"{model.name}: skipped ({error})")
            print(f"  skipped: {error}\n")
            continue
        built += 1
        for line in check_index(index, metadata, chunks):
            print(f"  OK  {line}")
        for path in index_paths(index_name(model, args.template), args.index_dir):
            if path.is_file():
                print(f"      {shown(path)}   {path.stat().st_size / 1e6:.2f} MB")
        print_test_search(model, args.template, args.index_dir, args.query, args.k, args.doc, args.kind,
                          args.cache_dir)
        print()
    print(f"{built} of {len(models)} index(es) built.")
    return 0 if built else 1


if __name__ == "__main__":
    sys.exit(main())
