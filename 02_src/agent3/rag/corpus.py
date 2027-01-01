"""Read access to data/chunks.jsonl, shared by the rag modules."""

from __future__ import annotations

import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHUNKS_PATH = ROOT / "data" / "chunks.jsonl"

# Names used when showing an article to a person or an agent.
DOC_NAMES = {"LAW": "PDPL Law", "IR": "Implementing Regulation", "TRANSFER": "Transfer Regulation"}


def display_name(doc: str, article: int) -> str:
    """"PDPL Law, Article 29"."""
    return f"{DOC_NAMES.get(doc, doc)}, Article {article}"


@lru_cache(maxsize=None)
def load_chunks(path: Path = CHUNKS_PATH) -> tuple[dict, ...]:
    """All chunks in file order (documents LAW -> IR -> TRANSFER, then article and paragraph)."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found; run data_preparation.py first")
    with path.open(encoding="utf-8") as fh:
        return tuple(json.loads(line) for line in fh if line.strip())


@lru_cache(maxsize=None)
def articles_by_key(path: Path = CHUNKS_PATH) -> dict[tuple[str, int], tuple[dict, ...]]:
    """{(doc, article): chunks of that article in order}."""
    grouped: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for chunk in load_chunks(path):
        grouped[(chunk["doc"], chunk["article"])].append(chunk)
    return {key: tuple(chunks) for key, chunks in grouped.items()}


def get_article(doc: str, article: int) -> str | None:
    """Every paragraph of an article in order as one text, or None if there is no such article.

    Each numbered paragraph gets its number back ("6- ..."), the form the documents print and the
    form citations use; a lead-in has none. Article 1 is not a chunk, so definitions still come
    only from rag/glossary.py.

    It lives here rather than in rag/store.py, which re-exports it, because it needs nothing but
    the chunks: Agent 4 looks LAW 29 up directly when the cross-border scope fires, and importing
    store.py for it would pull numpy, faiss and the embedding stack into preflight/.
    """
    chunks = articles_by_key().get((doc, int(article)))
    if not chunks:
        return None
    return "\n".join(c["text"] if c["paragraph"] is None else f"{c['paragraph']}- {c['text']}"
                     for c in chunks)


@lru_cache(maxsize=None)
def doc_order(path: Path = CHUNKS_PATH) -> dict[str, int]:
    """{doc: position}, following the order of documents in chunks.jsonl (LAW, IR, TRANSFER)."""
    order: dict[str, int] = {}
    for chunk in load_chunks(path):
        order.setdefault(chunk["doc"], len(order))
    return order
