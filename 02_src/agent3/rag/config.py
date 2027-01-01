"""Every setting Agent 3 reads, and nothing else.

The settings that drove the model and provider experiments are gone: the tag
`agent3-experiments` holds that code, and `evaluation/agent3/EXPERIMENTS.md` holds what it measured and
why these values were chosen. What is left is what a run actually uses.

API keys live in the environment, or in a `.env` beside this package (see `.env.example`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EMBEDDINGS_DIR = ROOT / "embeddings"        # the vector cache and the query cache
ENV_PATH = ROOT / ".env"

MODES = ("document", "query")               # what embed() is embedding: a chunk, or a search query


# ---- The embedding model (rag/embeddings.py, rag/store.py) ----------------------
@dataclass(frozen=True)
class EmbeddingModel:
    name: str                   # short name, used for the cache files and the index
    provider: str               # the key into embeddings.BACKENDS
    model_id: str               # the provider's id for the model
    max_tokens: int             # longer inputs are cut off by the model
    query_prefix: str = ""      # text put in front of every query
    document_prefix: str = ""   # text put in front of every chunk
    query_options: dict = field(default_factory=dict)     # extra API request fields for queries
    document_options: dict = field(default_factory=dict)  # extra API request fields for chunks
    api_key_env: str | None = None        # the environment variable holding the key
    price_per_million_tokens: float = 0.0  # USD, for the cost estimate
    batch_size: int = 32
    enabled: bool = True
    source: str = ""            # where the settings above were checked

    def prefix(self, mode: str) -> str:
        return self.query_prefix if mode == "query" else self.document_prefix

    def options(self, mode: str) -> dict:
        return self.query_options if mode == "query" else self.document_options

    @property
    def is_api(self) -> bool:
        return self.api_key_env is not None


# One model. Seven others were benchmarked against it and are recorded in evaluation/agent3/EXPERIMENTS.md.
EMBEDDING_MODELS: list[EmbeddingModel] = [
    EmbeddingModel(
        # No query/document setting: both sides are embedded the same way.
        name="openai-3-large", provider="openai", model_id="text-embedding-3-large", max_tokens=8_191,
        api_key_env="OPENAI_API_KEY", price_per_million_tokens=0.13, batch_size=128,
        source="https://platform.openai.com/docs/guides/embeddings",
    ),
]
DEFAULT_EMBEDDING_MODEL = "openai-3-large"  # the model every run embeds and searches with

# ---- What text each chunk is embedded as (rag/embeddings.py chunk_text) ---------
# The stored chunk text never changes; this only decides the text the vector is made from.
#   "title"             "{title}\n{text}" (LAW articles have no title: the text alone)
#   "header"            "{document}, Article {n}: {title}\n{text}"
#   "header+paragraph"  the same with ", Paragraph {p}" after the article number
#   "header+related"    the header; an article with no title gets the titles of its CROSS_REFS partners
DOCUMENT_TEXTS = ("title", "header", "header+paragraph", "header+related")
DOCUMENT_TEXT = "header+paragraph"          # the one in use; the index is named after it

# ---- Who writes a point's search queries (rag/query_builder.py) -----------------
# False  RuleBasedQueryBuilder: a template per topic, no API call
# True   OpenAIQueryBuilder: a model writes the queries from the evidence and the answers,
#        cached in embeddings/finding_queries.json, falling back to the templates on any error
# The environment variable USE_LLM_QUERY_REWRITE (1/true/yes/on) overrides this.
USE_LLM_QUERY_REWRITE = True
MAX_QUERIES_PER_FINDING = 3                 # at most this many queries per point

# Where the chat model is called. "cap" is the field that limits the reply: OpenAI's newer models
# refuse "max_tokens" and want "max_completion_tokens". "extra" rides every request: temperature 0
# with reasoning off is what the project requires of a model call (C1), because a report
# whose evidence changes between runs is not defensible.
#
# It reduces the variation without removing it. Measured over broken_shop's twelve points with the
# query cache cleared: 5 of 12 queries identical without these settings, 7 of 12 with
# them. OpenAI's seed is best-effort and no request parameter makes this API reproducible. What
# does is the cache in embeddings/finding_queries.json, keyed by the prompts and the point: with it
# kept, three runs returned the same entries exactly. That file is gitignored, so reproducibility
# holds for reruns on one machine and not across machines.
CHAT_PROVIDERS = {
    "openai": {"url": "https://api.openai.com/v1/chat/completions", "key_env": "OPENAI_API_KEY",
               "cap": "max_completion_tokens",
               "extra": {"temperature": 0, "reasoning_effort": "none", "seed": 0},
               "source": "https://platform.openai.com/docs/api-reference/chat"},
}
QUERY_BUILDER_PROVIDER = "openai"           # the key into CHAT_PROVIDERS
QUERY_BUILDER_LLM = "gpt-5.6-luna"          # OpenAI's own id, which never carries a vendor prefix
# A cap on the reply. Three short queries need a few hundred tokens, but a reasoning model spends
# most of its budget thinking, so the cap has to leave room for that.
QUERY_BUILDER_MAX_TOKENS = 2_000
QUERY_BUILDER_PRICE_PER_MILLION = (0.20, 1.20)   # USD per million input, output tokens

# ---- Retrieval: point in, article paragraphs out (rag/retrieve.py) --------------
# Every query is searched twice, by vector over the FAISS index and by keyword over BM25, and the
# rankings are merged by reciprocal rank fusion. Both halves always run: there is no first-stage
# choice to make.
AGENT3_VECTOR_TOP_K = 20            # candidates per query from the FAISS index
AGENT3_BM25_TOP_K = 20              # candidates per query from BM25
RRF_K = 60                          # the usual reciprocal rank fusion constant (not tuned)

# Paragraphs kept per point, best first. Five, not three: measured over broken_shop
# and Flask-O-shop, a repo nothing was tuned against. At three, 3 of Flask-O-shop's 14 points and 1
# of broken_shop's 12 came back with no correct article at all; at five, none did. GET /search
# gained LAW 13(2), POST /stripe-webhook gained LAW 11(3), POST /admin/edit gained IR 23 and
# broken_shop's phone field gained LAW 13(1) -- each its only correct article, at rank 4 or 5. The
# right-answer rate barely moved (45% to 46%, and 58% to 57%), so this buys coverage rather than
# precision: a missing article cannot be recovered downstream, while a wrong one is filtered by
# Agent 4's relevance gate. Token budgets are not a constraint on this project.
AGENT3_TOP_PARAGRAPHS = 5

# The floor below which a paragraph is not worth returning, on the scale relevance_score is
# actually reported on. With AGENT3_RERANKER None that is the reciprocal rank fusion score, not a
# reranker's 0-1 output. Measured over the three fixtures, 220 candidates: the scores run 0.0149 to
# 0.0724, and every point's top three sit between 0.029 and 0.045 whether its articles are right or
# wrong. So a threshold on this scale cannot tell a good match from a bad one -- fusion measures
# whether two rankings agree, not whether an article applies. What it can tell is that nothing
# agreed at all: a single appearance in one ranking is worth at most 1/(RRF_K + 1) = 0.0164. The
# floor sits just above that, so a paragraph only one query's one retriever saw is not an answer.
MIN_RELEVANCE = 0.0165

AGENT3_SCHEMA = ROOT / "schemas" / "agent3_output.json"


# ---- Reranking: off, and deliberately kept (rag/rerank.py) ---------------------
@dataclass(frozen=True)
class Reranker:
    name: str
    provider: str               # isaacus | cross_encoder | qwen3_reranker
    model_id: str
    max_tokens: int             # longer article texts are cut off (isaacus chunks them instead)
    api_key_env: str | None = None
    price_per_million_tokens: float = 0.0
    instruction: str = ""       # qwen3_reranker: the task description
    batch_size: int = 8
    enabled: bool = True
    source: str = ""

    @property
    def is_api(self) -> bool:
        return self.api_key_env is not None


# Three rerankers, all wired and none running. A reranker is the one known way to lift precision,
# so the wiring is kept: turning one on is a change to AGENT3_RERANKER, not a rewrite. What each
# scored is in evaluation/agent3/EXPERIMENTS.md.
RERANKERS: list[Reranker] = [
    Reranker(
        # Legal reranker; scores 0-1; long texts are chunked by the API, so nothing is cut off.
        name="kanon-2-reranker", provider="isaacus", model_id="kanon-2-reranker", max_tokens=1_000_000,
        api_key_env="ISAACUS_API_KEY", price_per_million_tokens=0.35,
        source="https://isaacus.com/docs/api-reference/rerankings/reranking",
    ),
    Reranker(
        # Small, fast, local (about 40 ms per article here), but trained on web search.
        name="ms-marco-minilm", provider="cross_encoder", model_id="cross-encoder/ms-marco-MiniLM-L-6-v2",
        max_tokens=512, batch_size=16, source="https://huggingface.co/cross-encoder/ms-marco-MiniLM-L-6-v2",
    ),
    Reranker(
        # About 2 s per article on this CPU, so about 40 s per point.
        name="qwen3-reranker-0.6b", provider="qwen3_reranker", model_id="Qwen/Qwen3-Reranker-0.6B",
        max_tokens=8_192, batch_size=4, enabled=False,
        instruction="Given a compliance finding about how a system handles personal data, judge whether this "
                    "article of the Saudi Personal Data Protection Law or its regulations applies to it",
        source="https://huggingface.co/Qwen/Qwen3-Reranker-0.6B",
    ),
]
# None: there is no Isaacus key and there will not be one, so the
# fusion score is what relevance_score reports. A name from RERANKERS turns reranking back on.
AGENT3_RERANKER: str | None = None

# What a reranker, if one is turned on, reads the candidates against. Measured on the fixtures:
# "evidence" alone separates a good candidate from a random paragraph 2.2x, "queries" alone 32x,
# both together 9x. A legal reranker scores code evidence poorly, so the queries carry the
# documents' vocabulary while the evidence keeps what is specific to this point.
AGENT3_RERANK_AGAINST = "evidence+queries"          # "evidence" | "queries" | "evidence+queries"
