"""Embedding models behind one interface, with an on-disk cache of the corpus vectors.

    embed(texts, mode, model=None)     mode is "document" or "query"

Every model is one entry in rag/config.py (EMBEDDING_MODELS). This module reads the
provider, prefixes and request options from that entry, so adding a model never
changes retrieval code. Every vector comes back L2-normalized as float32, so a dot
product is the cosine similarity.

Corpus vectors are cached in embeddings/<model>.npy with <model>_ids.json and
<model>_meta.json. They are reused as long as the embedded chunks and the model's
settings are unchanged, so rerunning a benchmark doesn't pay for API calls twice.
Article 1 (the glossary) is never embedded: see rag/glossary.py.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import statistics
import time
import urllib.error
import urllib.request
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from rag.config import (
    DEFAULT_EMBEDDING_MODEL,
    DOCUMENT_TEXT,
    DOCUMENT_TEXTS,
    EMBEDDING_MODELS,
    EMBEDDINGS_DIR,
    ENV_PATH,
    MODES,
    EmbeddingModel,
)
from rag.corpus import DOC_NAMES, articles_by_key, load_chunks
from rag.glossary import assert_no_glossary_chunks

logger = logging.getLogger(__name__)


class ModelUnavailable(RuntimeError):
    """The model can't run here (missing API key or package). Callers skip it with a warning."""


class EmbeddingError(RuntimeError):
    """The provider returned an error that retrying won't fix."""


# What OpenAI answers, 429, when the account can't pay for a request, and what each is said as, in the words Agent 1's
# and Agent 4's calls use for the same answer (scanner/interpret.py). The spend limit is checked first, since it may be
# typed insufficient_quota as well.
NO_CREDIT = "the OpenAI account has no credit left: add credit to it, then run this again"
SPEND_LIMIT = "the OpenAI project has reached its spending limit: raise the limit, then run this again"
SPENT_QUOTA, SPEND_LIMIT_REACHED = "insufficient_quota", "project_spend_limit_exceeded"


class CannotSpend(EmbeddingError):
    """OpenAI answered the last try that the account can't pay for it. ``said`` is the plain sentence for it."""

    said = ""


class NoCredit(CannotSpend):
    """OpenAI answered 429 insufficient_quota to the last try: the account has no credit left."""

    said = NO_CREDIT


class SpendLimitReached(CannotSpend):
    """OpenAI answered 429 project_spend_limit_exceeded to the last try: the project reached its spending limit."""

    said = SPEND_LIMIT


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

def get_model(model: str | EmbeddingModel | None = None) -> EmbeddingModel:
    """The registry entry for a model name (the default model when None)."""
    if isinstance(model, EmbeddingModel):
        return model
    name = model or DEFAULT_EMBEDDING_MODEL
    for entry in EMBEDDING_MODELS:
        if entry.name == name:
            return entry
    raise ValueError(f"unknown embedding model {name!r}; registered: {[m.name for m in EMBEDDING_MODELS]}")


def enabled_models() -> list[EmbeddingModel]:
    return [m for m in EMBEDDING_MODELS if m.enabled]


def validate_registry(models: Sequence[EmbeddingModel] = EMBEDDING_MODELS,
                      default: str = DEFAULT_EMBEDDING_MODEL) -> None:
    """Raise ValueError if a registry entry can't work."""
    names = [m.name for m in models]
    problems = [f"model name {n!r} is used {names.count(n)} times" for n in sorted(set(names)) if names.count(n) > 1]
    for m in models:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", m.name):
            problems.append(f"{m.name!r}: name must be lowercase letters, digits, '.', '_' or '-' "
                            "(it is used as a file name)")
        if m.provider not in BACKENDS:
            problems.append(f"{m.name}: unknown provider {m.provider!r}; use one of {sorted(BACKENDS)}")
        elif BACKENDS[m.provider].needs_key and not m.api_key_env:
            problems.append(f"{m.name}: provider {m.provider} needs api_key_env")
        if m.max_tokens <= 0 or m.batch_size <= 0:
            problems.append(f"{m.name}: max_tokens and batch_size must be positive")
    if default not in names:
        problems.append(f"DEFAULT_EMBEDDING_MODEL {default!r} is not in the registry")
    if problems:
        raise ValueError("embedding registry: " + "; ".join(problems))


# --------------------------------------------------------------------------
# .env and HTTP
# --------------------------------------------------------------------------

def load_env(path: Path = ENV_PATH) -> None:
    """Read KEY=VALUE lines from .env into os.environ. Variables already set are kept."""
    if not Path(path).is_file():
        return
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def api_key(model: EmbeddingModel) -> str:
    load_env()
    key = os.environ.get(model.api_key_env or "", "").strip()
    if not key:
        raise ModelUnavailable(f"{model.api_key_env} is not set in .env")
    return key


MAX_RETRIES = 6
RETRY_STATUSES = {408, 409, 429, 500, 502, 503, 504}


def post_json(url: str, body: dict, key: str, timeout: float = 120.0) -> dict:
    """POST a JSON body with a bearer key. Rate limits, server errors and a reply that isn't JSON are retried with
    backoff, and a try that succeeds after a retry is logged.

    A reply that isn't JSON -- a proxy's error page, a body cut off -- is retried like a server error:
    it once raised at the first try, and reached the page as an internal error rather than as the AI service not
    responding. A spent quota is retried like any 429, and raised as NoCredit when the retries run out.
    """
    data = json.dumps(body).encode("utf-8")
    for attempt in range(MAX_RETRIES + 1):
        request = urllib.request.Request(url, data=data, method="POST", headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")
            if error.code not in RETRY_STATUSES or attempt == MAX_RETRIES:
                raise _refused(url, error.code, detail) from None
            wait = _retry_after(error.headers.get("Retry-After"), attempt)
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == MAX_RETRIES:
                raise EmbeddingError(f"{url} unreachable: {error}") from None
            wait = _retry_after(None, attempt)
        else:
            try:
                answer = json.loads(raw.decode("utf-8"))
            except ValueError:
                if attempt == MAX_RETRIES:
                    raise EmbeddingError(f"{url} answered with something that isn't JSON") from None
                wait = _retry_after(None, attempt)
            else:
                if attempt:
                    logger.info("%s answered on attempt %d of %d, after %d retr%s", url, attempt + 1,
                                MAX_RETRIES + 1, attempt, "y" if attempt == 1 else "ies")
                return answer
        warnings.warn(f"{url}: retrying in {wait:.0f}s (attempt {attempt + 1} of {MAX_RETRIES})")
        time.sleep(wait)
    raise AssertionError("unreachable")


def _refused(url: str, status: int, detail: str) -> EmbeddingError:
    """The error for an HTTP answer no retry can change: an account that can't pay said plainly, anything else with
    its body."""
    try:
        error = json.loads(detail).get("error") or {}
        named = {error.get("code"), error.get("type")}
    except (ValueError, AttributeError):
        named = set()
    if status == 429:
        for code, plainly in ((SPEND_LIMIT_REACHED, SpendLimitReached), (SPENT_QUOTA, NoCredit)):
            if code in named:
                return plainly(f"{url} returned HTTP 429 {code}: {plainly.said}")
    return EmbeddingError(f"{url} returned HTTP {status}: {detail[:500]}")


def _retry_after(header: str | None, attempt: int) -> float:
    try:
        return min(float(header), 120.0)
    except (TypeError, ValueError):
        return min(2.0 ** attempt, 60.0)


def batched(items: Sequence, size: int) -> Iterable[Sequence]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


# --------------------------------------------------------------------------
# Providers
# --------------------------------------------------------------------------

class Backend:
    """One provider. embed() gets texts that already carry the model's prefix."""

    needs_key = False
    exact_tokens = False  # False: token counts are estimated (about 4 characters per token)

    def __init__(self, model: EmbeddingModel):
        self.model = model

    def embed(self, texts: Sequence[str], mode: str) -> tuple[np.ndarray, int | None]:
        """Return (vectors, tokens billed or None)."""
        raise NotImplementedError

    def count_tokens(self, texts: Sequence[str]) -> list[int]:
        return [math.ceil(len(t) / 4) for t in texts]


class OpenAIBackend(Backend):
    """The one embedding provider Agent 3 uses: {input, model} -> data[].embedding."""

    needs_key = True
    url = "https://api.openai.com/v1/embeddings"

    def __init__(self, model: EmbeddingModel):
        super().__init__(model)
        self.key = api_key(model)

    def embed(self, texts, mode):
        vectors, tokens = [], 0
        for batch in batched(list(texts), self.model.batch_size):
            body = {"input": list(batch), "model": self.model.model_id, **self.model.options(mode)}
            data = post_json(self.url, body, self.key)
            vectors += [row["embedding"] for row in sorted(data["data"], key=lambda r: r["index"])]
            tokens += data.get("usage", {}).get("total_tokens", 0)
        return np.asarray(vectors, dtype=np.float32), tokens


# Kept for rag/rerank.py, which is deliberately off but wired: a local reranker would run here.
LOCAL_DTYPE = "float32"


def _device() -> str:
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"


BACKENDS: dict[str, type[Backend]] = {"openai": OpenAIBackend}


_LOADED: dict[str, Backend] = {}


def backend(model: str | EmbeddingModel | None = None) -> Backend:
    """The loaded backend for a model, created once per run. Raises ModelUnavailable."""
    entry = get_model(model)
    loaded = _LOADED.get(entry.name)
    if loaded is None or loaded.model != entry:
        if entry.provider not in BACKENDS:
            raise ValueError(f"{entry.name}: unknown provider {entry.provider!r}")
        loaded = _LOADED[entry.name] = BACKENDS[entry.provider](entry)
    return loaded


# --------------------------------------------------------------------------
# The interface
# --------------------------------------------------------------------------

def l2_normalize(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1.0, norms)


def embed(texts: Sequence[str], mode: str, model: str | EmbeddingModel | None = None) -> np.ndarray:
    """Embed texts with one model: a float32 array of shape (len(texts), dim), every row L2-normalized.

    mode is "document" for chunks and "query" for findings; the model's registry entry
    decides what that changes (a prefix, an API field, or nothing).
    """
    return embed_with_stats(texts, mode, model).vectors


@dataclass
class EmbedResult:
    vectors: np.ndarray
    seconds: float
    tokens: int                 # billed tokens when the API reports them, else counted/estimated
    token_counts: list[int]     # per text, including the prefix
    tokens_exact: bool
    truncated: list[int] = field(default_factory=list)  # positions of texts longer than max_tokens


def embed_with_stats(texts: Sequence[str], mode: str, model: str | EmbeddingModel | None = None) -> EmbedResult:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, not {mode!r}")
    entry = get_model(model)
    engine = backend(entry)
    inputs = [entry.prefix(mode) + t for t in texts]
    counts = engine.count_tokens(inputs)
    truncated = [i for i, n in enumerate(counts) if n > entry.max_tokens]
    start = time.perf_counter()
    vectors, billed = engine.embed(inputs, mode)
    seconds = time.perf_counter() - start
    if vectors.shape[0] != len(inputs):
        raise EmbeddingError(f"{entry.name} returned {vectors.shape[0]} vectors for {len(inputs)} texts")
    return EmbedResult(l2_normalize(vectors), seconds, billed or sum(counts), counts,
                       engine.exact_tokens or bool(billed), truncated)


# --------------------------------------------------------------------------
# Corpus cache
# --------------------------------------------------------------------------

def chunk_text(chunk: dict, template: str = DOCUMENT_TEXT) -> str:
    """What gets embedded for a chunk under a DOCUMENT_TEXTS template (see rag/config.py).

    The same template is used for every model, so comparisons stay fair; the chunk's stored
    text never changes.
    """
    if template not in DOCUMENT_TEXTS:
        raise ValueError(f"document text must be one of {DOCUMENT_TEXTS}, not {template!r}")
    title, text = chunk.get("title") or "", chunk["text"]
    if template == "title":
        return f"{title}\n{text}" if title else text
    header = f"{DOC_NAMES.get(chunk['doc'], chunk['doc'])}, Article {chunk['article']}"
    if template == "header+paragraph" and chunk.get("paragraph") is not None:
        header += f", Paragraph {chunk['paragraph']}"
    if title:
        header += f": {title}"
    elif template == "header+related":
        related = related_titles(chunk["doc"], chunk["article"])
        if related:
            header += f" (related: {'; '.join(related)})"
    return f"{header}\n{text}"


def related_titles(doc: str, article: int) -> list[str]:
    """Titles of an article's CROSS_REFS partners, in document order (untitled partners left out)."""
    from rag.cross_refs import get_related  # here, not at the top: cross_refs checks its map on import
    by_key = articles_by_key()
    return [by_key[p][0]["title"] for p in get_related(doc, article) if p in by_key and by_key[p][0]["title"]]


def corpus_cache_name(model_name: str, template: str = DOCUMENT_TEXT) -> str:
    """Cache name of a model's corpus vectors: one cache per document text, so switching doesn't re-embed."""
    return model_name if template == "title" else f"{model_name}_doc-{template}"


def content_hash(ids: Sequence[str], texts: Sequence[str]) -> str:
    return hashlib.sha256(json.dumps([list(ids), list(texts)], ensure_ascii=False).encode("utf-8")).hexdigest()


def _settings(model: EmbeddingModel, mode: str) -> dict:
    """Everything about the model that changes its vectors. A change means re-embedding."""
    settings = {"provider": model.provider, "model_id": model.model_id, "mode": mode, "prefix": model.prefix(mode),
                "options": model.options(mode), "max_tokens": model.max_tokens}
    if not model.is_api:
        settings["dtype"] = LOCAL_DTYPE
    return settings


def cache_paths(name: str, cache_dir: Path = EMBEDDINGS_DIR) -> tuple[Path, Path, Path]:
    """(<name>.npy, <name>_ids.json, <name>_meta.json)."""
    cache_dir = Path(cache_dir)
    return cache_dir / f"{name}.npy", cache_dir / f"{name}_ids.json", cache_dir / f"{name}_meta.json"


@dataclass
class CachedEmbeddings:
    ids: list[str]
    vectors: np.ndarray
    meta: dict
    from_cache: bool


def load_cached(name: str, cache_dir: Path = EMBEDDINGS_DIR) -> CachedEmbeddings | None:
    vectors_path, ids_path, meta_path = cache_paths(name, cache_dir)
    if not (vectors_path.is_file() and ids_path.is_file() and meta_path.is_file()):
        return None
    ids = json.loads(ids_path.read_text(encoding="utf-8"))
    vectors = np.load(vectors_path)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if vectors.shape[0] != len(ids):
        return None
    return CachedEmbeddings(ids, vectors, meta, from_cache=True)


def _id_records(ids: Iterable[str]) -> list[dict]:
    """Chunk ids ("IR_26_6") as {"id", "article"} records, for the Article 1 check."""
    return [{"id": i, "article": int(i.split("_")[1])} for i in ids]


def _cached_embed(model: EmbeddingModel, cache_name: str, ids: list[str], texts: list[str], mode: str,
                  cache_dir: Path, force: bool, one_at_a_time: bool = False) -> CachedEmbeddings:
    digest = content_hash(ids, texts)
    cached = None if force else load_cached(cache_name, cache_dir)
    if (cached and cached.ids == ids and cached.meta.get("content_hash") == digest
            and cached.meta.get("settings") == _settings(model, mode)):
        return cached

    if one_at_a_time:
        # One text per call, as retrieval sends queries; the median call time is the query latency.
        if not model.is_api:
            embed_with_stats(texts[:1], mode, model)     # loads the model and warms it up, not timed
        results = [embed_with_stats([t], mode, model) for t in texts]
        vectors = np.vstack([r.vectors for r in results])
        latency_ms = statistics.median(r.seconds for r in results) * 1000
        result = EmbedResult(vectors, sum(r.seconds for r in results), sum(r.tokens for r in results),
                             [n for r in results for n in r.token_counts], all(r.tokens_exact for r in results),
                             [i for i, r in enumerate(results) if r.truncated])
    else:
        result, latency_ms = embed_with_stats(texts, mode, model), None

    meta = {
        "model": model.name,
        "model_id": model.model_id,
        "provider": model.provider,
        "dimension": int(result.vectors.shape[1]),
        "count": len(ids),
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "content_hash": digest,
        "settings": _settings(model, mode),
        "seconds": round(result.seconds, 3),
        "latency_ms": round(latency_ms, 1) if latency_ms is not None else None,
        "tokens": result.tokens,
        "tokens_exact": result.tokens_exact,
        "max_tokens_in_one_text": max(result.token_counts, default=0),
        "truncated_ids": [ids[i] for i in result.truncated],
    }
    vectors_path, ids_path, meta_path = cache_paths(cache_name, cache_dir)
    vectors_path.parent.mkdir(parents=True, exist_ok=True)
    np.save(vectors_path, result.vectors)
    ids_path.write_text(json.dumps(ids, ensure_ascii=False), encoding="utf-8")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return CachedEmbeddings(ids, result.vectors, meta, from_cache=False)


def embed_corpus(model: str | EmbeddingModel | None = None, chunks: Sequence[dict] | None = None,
                 cache_dir: Path = EMBEDDINGS_DIR, force: bool = False,
                 template: str = DOCUMENT_TEXT) -> CachedEmbeddings:
    """Embed every chunk of data/chunks.jsonl, or reuse the cache if nothing changed.

    template is the DOCUMENT_TEXTS entry deciding what is embedded for each chunk.

    Warns when a chunk is longer than the model's max tokens, because the model cuts it off.
    Raises ModelUnavailable when the model can't run here.
    """
    entry = get_model(model)
    chunks = list(load_chunks() if chunks is None else chunks)
    assert_no_glossary_chunks(chunks)
    ids = [c["id"] for c in chunks]
    if len(set(ids)) != len(ids):
        raise ValueError("chunk ids are not unique; rerun data_preparation.py")
    result = _cached_embed(entry, corpus_cache_name(entry.name, template), ids,
                           [chunk_text(c, template) for c in chunks], "document", Path(cache_dir), force)
    assert_no_glossary_chunks(_id_records(result.ids))
    cut = result.meta["truncated_ids"]
    if cut:
        warnings.warn(f"{entry.name}: {len(cut)} chunk(s) longer than {entry.max_tokens} tokens are cut off: "
                      f"{', '.join(cut)}", stacklevel=2)
    return result


def embed_queries(queries: dict[str, str], model: str | EmbeddingModel | None = None,
                  cache_dir: Path = EMBEDDINGS_DIR, force: bool = False, tag: str = "") -> CachedEmbeddings:
    """Embed {query id: text} one query per call, caching the vectors and the median latency.

    tag names a separate cache (<model>_queries<tag>) for another version of the same queries,
    e.g. their rewrites, so the versions don't overwrite each other.
    """
    entry = get_model(model)
    return _cached_embed(entry, f"{entry.name}_queries{tag}", list(queries), list(queries.values()), "query",
                         Path(cache_dir), force, one_at_a_time=True)


def estimate_corpus_tokens(model: str | EmbeddingModel | None = None, chunks: Sequence[dict] | None = None,
                           template: str = DOCUMENT_TEXT) -> int:
    """Rough token count of the corpus (about 4 characters per token), for cost estimates without a key."""
    entry = get_model(model)
    chunks = load_chunks() if chunks is None else chunks
    return sum(math.ceil(len(entry.document_prefix + chunk_text(c, template)) / 4) for c in chunks)


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------

class DenseIndex:
    """Exact cosine search over one model's cached corpus vectors.

    The corpus is a few hundred chunks, so a plain dot product is instant. Build the
    cache first with embed_corpus(); searching only embeds the query.
    """

    def __init__(self, model: str | EmbeddingModel | None = None, cache_dir: Path = EMBEDDINGS_DIR,
                 template: str = DOCUMENT_TEXT):
        self.model = get_model(model)
        self.template = template
        cached = load_cached(corpus_cache_name(self.model.name, template), cache_dir)
        if cached is None:
            raise FileNotFoundError(f"no cached vectors for {self.model.name} with document text {template!r}; "
                                    f"run embed_corpus({self.model.name!r}, template={template!r})")
        assert_no_glossary_chunks(_id_records(cached.ids))
        self.ids, self.vectors = cached.ids, cached.vectors

    def search_vector(self, query_vector: np.ndarray, k: int | None = None) -> list[tuple[str, float]]:
        scores = self.vectors @ np.asarray(query_vector, dtype=np.float32)
        order = np.argsort(-scores, kind="stable")[:k]
        return [(self.ids[i], float(scores[i])) for i in order]

    def search(self, query: str, k: int = 20) -> list[tuple[str, float]]:
        """The k chunks closest to query, best first, as (chunk id, cosine score)."""
        return self.search_vector(embed([query], "query", self.model)[0], k)


validate_registry()
