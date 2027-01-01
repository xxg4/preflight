"""Paragraph retrieval for Agent 3: vector search, keyword search, fusion, then reranking.

    paragraphs_for(finding, queries) -> [Match]

rag/retrieval.py answers a finding written as a sentence and returns whole articles. This module
answers a Finding built from a scan (rag/findings.py) whose queries come from
rag/query_builder.py, and returns single paragraphs, because Agent 4 cites "Article X,
Paragraph Y". The steps, all settings in rag/config.py:

1. Vector search: every query is embedded as a query and looked up in the model's FAISS index
   (rag/store.py), AGENT3_VECTOR_TOP_K chunks each.
2. Keyword search: the same queries run through BM25 over the same chunk texts (rag/bm25.py),
   AGENT3_BM25_TOP_K chunks each.
3. Fusion: every list, from every query and both kinds of search, is merged by reciprocal rank
   fusion (rag/hybrid.py), so a chunk that several queries agree on rises.
4. Reranking: the reranker reads the candidates against the finding itself. What that text holds
   is AGENT3_RERANK_AGAINST: the evidence and answers, the queries, or both. Both is the default
   and was measured, because a legal reranker scores raw code evidence about as highly as an
   unrelated paragraph (see the note in rag/config.py). Scores are put on a 0-1 scale, the best
   AGENT3_TOP_PARAGRAPHS are kept, and anything below MIN_RELEVANCE is dropped. A finding can end
   with nothing, which is a real answer: the caller reports it as unmatched.

   With no reranker set, relevance_score is the fusion score instead, and MIN_RELEVANCE is on that
   scale: it drops a paragraph that only one query's one retriever saw, and nothing more. Fusion
   measures agreement between rankings, not whether an article applies, so unmatched_findings then
   means "nothing two rankings agreed on" rather than "nothing relevant".

The paragraph comes back whole, sub-items included, exactly as data_preparation.py stored it.
Nothing here cuts a paragraph down to the sentence that matched.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from rag.bm25 import corpus_index
from rag.config import (
    AGENT3_BM25_TOP_K,
    AGENT3_RERANK_AGAINST,
    AGENT3_RERANKER,
    AGENT3_TOP_PARAGRAPHS,
    AGENT3_VECTOR_TOP_K,
    DOCUMENT_TEXT,
    MIN_RELEVANCE,
    RRF_K,
    EmbeddingModel,
)
from rag.corpus import display_name, load_chunks
from rag.embeddings import embed, get_model
from rag.findings import Finding, stays_in_kingdom
from rag.hybrid import rrf
from rag.rerank import score_passages
from rag.store import INDEX_DIR, Store


@dataclass
class Match:
    """One paragraph that answers a finding."""

    chunk_id: str                 # "IR_26_6"
    doc: str
    article: int
    paragraph: int | None
    title: str
    text: str                     # the whole paragraph, sub-items included
    relevance_score: float | None  # the fusion score, or a reranker's; None when nothing ranked it
    found_by: list[str]           # the queries whose list it came from

    @property
    def display(self) -> str:
        """"PDPL Law, Article 6", or "Transfer Regulation, Article 7(1)" with a paragraph."""
        name = display_name(self.doc, self.article)
        return f"{name}({self.paragraph})" if self.paragraph is not None else name

    @property
    def citation(self) -> dict:
        return {"doc": self.doc, "article": self.article, "paragraph": self.paragraph}


DOCUMENTS = ("LAW", "IR", "TRANSFER")


# The instruments that are wholly about moving Personal Data out of the Kingdom. Hand-listed and
# deliberately small, like the cross-reference map: a scope decided by a pattern would grow quietly,
# and every article here is one an in-Kingdom finding must never be answered with.
CROSS_BORDER_DOCS = ("TRANSFER",)       # the Regulation on Personal Data Transfer outside the
                                        # Kingdom: every article is a condition, assessment or
                                        # exemption for a transfer
CROSS_BORDER_ARTICLES = (("LAW", 29),)  # the Law's own transfer article: "a Controller may Transfer
                                        # Personal Data outside the Kingdom", then the conditions,
                                        # the vital-interests exception and the delegation

# Checked and left out, because each imposes a duty that data staying in the Kingdom owes as well:
# LAW 13(4), the notice saying whether data is transferred; LAW 19, security during any transfer;
# LAW 31 and IR 33(5), records of processing; LAW 2, the Law's scope; LAW 33(4), the Competent
# Authority's reach over controllers abroad. The Implementing Regulation has no transfer article:
# LAW 29(4) delegated that, and it became the Transfer Regulation.


def is_cross_border(doc: str, article: int) -> bool:
    """Whether an article is one of the instruments that only apply when data leaves the Kingdom."""
    return doc in CROSS_BORDER_DOCS or (doc, article) in CROSS_BORDER_ARTICLES


# Two more scopes, at (doc, article, paragraph) rather than whole articles: each of these lives
# beside paragraphs of its own article that a startup does owe. Hand-listed for the reason the
# cross-border scope is: a scope decided by a pattern grows quietly, and every entry here is one
# that can never be an answer for the controller being scanned.

# 1. The Competent Authority's own powers. UNCONDITIONAL: no founder answer can make the
# regulator's rule-making, licensing, inspection or complaint-handling land on a controller.
#
# Every entry carries kind="authority" in data/chunks.jsonl, but the tag is not the filter: it also
# covers five chunks whose penalty falls on the violator, which is exactly what a founder needs to
# read. test_retrieve.py pins this list against the tag, so a rebuilt corpus that moves the line
# fails rather than silently changing what is searched.
AUTHORITY_CHUNKS = (
    ("LAW", 30, 1), ("LAW", 30, 4), ("LAW", 30, 5),          # who supervises, and its delegations
    ("LAW", 33, 1), ("LAW", 33, 2), ("LAW", 33, 3), ("LAW", 33, 4),   # licensing and monitoring
    ("LAW", 35, 2), ("LAW", 35, 3),                          # who prosecutes, and in which court
    ("LAW", 36, 2),                                          # the committee that decides violations
    ("LAW", 37, 1), ("LAW", 37, 2), ("LAW", 37, 3),          # inspectors' powers and seizure
    ("LAW", 42, None),                                       # the deadline for issuing the Regulations
    ("IR", 32, 4),                                           # rules for appointing a DPO
    ("IR", 33, 6),                                           # templates for processing records
    ("IR", 34, None), ("IR", 35, None), ("IR", 36, 3),       # registration and licensing rules
    ("IR", 37, 2), ("IR", 37, 3), ("IR", 37, 5), ("IR", 37, 6),        # handling complaints
    ("TRANSFER", 3, 1), ("TRANSFER", 3, 2), ("TRANSFER", 3, 3),        # the adequacy list
    ("TRANSFER", 4, 4),                                      # reviewing the safeguards
    ("TRANSFER", 8, None),                                   # issuing guides and guidelines
)
# Tagged "authority" in the corpus and deliberately searchable, because each lands on the
# controller rather than the regulator: LAW 35(1) the criminal penalty for disclosing Sensitive
# Data, LAW 35(4) its doubling on recidivism, LAW 36(1) the general fine of up to five million
# Riyals, LAW 38(1) confiscation of what the violation earned, LAW 38(2) publishing the judgment
# at the violator's expense. A founder needs all five.
AUTHORITY_TAGGED_BUT_KEPT = (("LAW", 35, 1), ("LAW", 35, 4), ("LAW", 36, 1),
                             ("LAW", 38, 1), ("LAW", 38, 2))

# 2. Articles that apply only to a Public Entity. CONDITIONAL on the founder's own legal_basis
# answer: excluded when they answered anything but public_entity, and never when the answer is
# missing, because an instrument nobody retrieves is nobody's to catch while an extra one is
# Agent 4's to filter.
PUBLIC_ENTITY_CHUNKS = (
    ("LAW", 6, 3),      # a lawful basis only "if the Controller is a Public Entity"
    ("LAW", 10, 3),     # an exemption from Article 10 only when "The Controller is a Public Entity"
    ("LAW", 15, 3),     # the same exemption for Disclosure, for the requesting Public Entity
    ("LAW", 39, None),  # the Public Entity's duty to discipline its own employees
    ("IR", 21, None),   # "Controls for Processing Personal Data for Public Interest Purposes"
)
# Checked and left searchable, because each binds a private controller even though it names a
# Public Entity: LAW 9(1), whose (a) limits access for every controller; LAW 25, where the Public
# Entity is the exception to a marketing rule that binds everyone else; IR 4(4), whose (a), (b),
# (c) and (e) are a startup's exemptions; IR 16(1), "Except Public Entities" -- the opposite case;
# IR 31, which binds every Controller copying documents Public Entities issue; and IR 32(1), whose
# (b) and (c) put a DPO duty on a private controller.
PUBLIC_ENTITY_BASIS = "public_entity"     # the one legal_basis answer that keeps the set in scope

# 3. Articles that only state the Law's scope or application: which processing it covers, when it
# takes effect, what it does not prejudice. UNCONDITIONAL, like the authority set. None is a duty a
# point can be judged against -- a founder can satisfy or violate LAW 19, and cannot do either to
# LAW 2 -- so none can ever be an answer.
#
# The evidence is Agent 4's, on a class of article the Judge kept getting wrong: over five evaluation
# runs the re-search loop brought LAW 2(1) back for broken_shop's S3_BUCKET every time, and the relevance gate kept it
# every time, because "the Law applies to processing in the Kingdom" reads to a model like an answer
# about where data is kept. Excluding it here, at the source, fixes the loop and the original search
# alike. Every candidate in the corpus was read before this list was written; the ones considered
# and kept are listed beneath it, with why.
SCOPE_CHUNKS = (
    ("LAW", 2, 1),          # the Law applies to processing in the Kingdom, and from outside it about residents
    ("LAW", 2, 2),          # personal or family use lies outside the Law's scope
    ("LAW", 3, None),       # nothing in the Law prejudices a better protection given by another law or treaty
    ("LAW", 32, None),      # "Repealed."
    ("LAW", 43, None),      # the Law comes into force 720 days after publication
    ("IR", 2, 1),           # the Regulation does not apply to personal or family use
    ("IR", 2, 2),           # what personal or family use means
    ("IR", 2, 3),           # what it does not mean: publishing, or professional, commercial or non-profit use
    ("IR", 38, None),       # publication of the Regulation, and when it takes effect
    ("TRANSFER", 9, None),  # the Transfer Regulation enters into force on publication
)
# Tagged "procedural" in the corpus, considered for this set, and deliberately kept searchable,
# because each still binds or serves the controller being scanned. test_agent3.py pins
# SCOPE_CHUNKS against the tag through this list, as the authority list is pinned through its own.
PROCEDURAL_KEPT = (
    ("LAW", 17, 2), ("LAW", 23, None), ("LAW", 24, None), ("LAW", 25, 3), ("LAW", 29, 4),
    #   "the Regulations shall set out ...": where a duty's detail lives, not a scope statement
    ("LAW", 34, None), ("IR", 37, 1), ("IR", 37, 4),   # the Data Subject's right to complain, and how
    ("LAW", 36, 3), ("LAW", 40, None),                  # the violator's right of appeal, and civil compensation
    ("IR", 8, 3), ("IR", 24, 4),                        # "does not prejudice" clauses inside duty articles
    ("TRANSFER", 3, 4),                                 # adequacy standards; sits beside 3(1-3), which are authority
    ("TRANSFER", 5, None),                              # the Law follows data onto an onward transfer: it binds
)
# IR 2(2) and 2(3) are tagged "definition" rather than "procedural"; they are in SCOPE_CHUNKS because
# they only say what Article 2's carve-out means, and the pin test checks them against that tag.
SCOPE_TAGGED_DEFINITION = (("IR", 2, 2), ("IR", 2, 3))


def out_of_scope(legal_basis: str | None = None) -> frozenset:
    """The (doc, article, paragraph) chunks no point in this run may retrieve.

    The authority set and the application set always. The public-entity set only when the founder
    answered legal_basis with something other than public_entity: unanswered stays liberal, on the
    same rule as the cross-border scope.
    """
    excluded = set(AUTHORITY_CHUNKS) | set(SCOPE_CHUNKS)
    if legal_basis and legal_basis != PUBLIC_ENTITY_BASIS:
        excluded |= set(PUBLIC_ENTITY_CHUNKS)
    return frozenset(excluded)


def scope_record(legal_basis: str | None) -> dict:
    """What legal_retrieval says about the three paragraph-level scopes, each with the rule that decided it."""
    applied = bool(legal_basis) and legal_basis != PUBLIC_ENTITY_BASIS
    return {
        "authority_scope": {
            "rule": "always excluded: the Competent Authority's own powers can never apply to a "
                    "controller, whatever the founder answers",
            "chunks": [list(chunk) for chunk in AUTHORITY_CHUNKS],
        },
        "application_scope": {
            "rule": "always excluded: an article that only states the Law's scope or application -- "
                    "which processing it covers, when it takes effect, what it does not prejudice -- "
                    "is never a duty a point can be judged against",
            "added": "2026-09-22, on Agent 4's evidence: the Judge kept LAW 2(1) as an answer in "
                     "every one of five evaluation runs",
            "chunks": [list(chunk) for chunk in SCOPE_CHUNKS],
        },
        "public_entity_scope": {
            "rule": "excluded when the founder's legal_basis answer is anything but "
                    f"{PUBLIC_ENTITY_BASIS!r}; kept in scope when it is that, and when it is "
                    "unanswered",
            "legal_basis": legal_basis,
            "applied": applied,
            "chunks": [list(chunk) for chunk in PUBLIC_ENTITY_CHUNKS] if applied else [],
        },
    }


def searchable_docs(finding: Finding) -> tuple[str, ...] | None:
    """The documents this finding's search may return, or None for all of them.

    The Transfer Regulation is ruled out when Agent 1's own region facts place every region the
    finding names inside the Kingdom. The queries are written by a model, and a model asked not to
    name a transfer names one anyway: for clean_shop's Dammam region it wrote "Storage of Personal
    Data within the Kingdom in GCP me-central2 in Dammam, including the requirements concerning
    Transfer outside the Kingdom", and the search obliged. A prompt cannot promise this, so the
    promise is kept here, where a decision Python already made narrows what the search can see.

    Nothing is ruled out when the facts place the data outside the Kingdom, when they place nothing
    at all, or when any other evidence raises a transfer: an instrument nobody retrieves is nobody's
    to catch, while an extra one is Agent 4's to filter.
    """
    if stays_in_kingdom(finding):
        return tuple(doc for doc in DOCUMENTS if doc not in CROSS_BORDER_DOCS)
    return None


def rerank_text(finding: Finding, queries: list[str], against: str = AGENT3_RERANK_AGAINST) -> str:
    """The text the reranker judges the candidates against (AGENT3_RERANK_AGAINST in config)."""
    if against == "queries":
        return "\n".join(queries)
    if against == "evidence":
        return evidence_text(finding)
    if against == "evidence+queries":
        return evidence_text(finding) + "\n" + "\n".join(queries)
    raise ValueError(f"AGENT3_RERANK_AGAINST must be evidence, queries or evidence+queries, "
                     f"not {against!r}")


def evidence_text(finding: Finding) -> str:
    """What the reranker reads the candidates against: the finding, its evidence and its answers."""
    lines = [finding.finding_ref]
    for evidence in finding.code_evidence:
        parts = [str(evidence.get(field)) for field in
                 ("field", "package", "route", "signal", "snippet", "implication", "purpose_guess")
                 if evidence.get(field)]
        if evidence.get("fields_accepted"):
            parts.append("fields: " + ", ".join(map(str, evidence["fields_accepted"])))
        if parts:
            lines.append(" ".join(parts))
    for answer in finding.answers:
        lines.append(f"{answer.get('question', '')} {answer.get('answer', '')}".strip())
    return "\n".join(line for line in lines if line.strip())


def vector_candidates(queries: list[str], model: str | EmbeddingModel | None, template: str,
                      index_dir: Path, top_k: int, docs: tuple[str, ...] | None = None,
                      excluded: frozenset = frozenset()) -> list[list[str]]:
    """One ranked list of chunk ids per query, from the FAISS index, within the search scope."""
    store = Store(model, template, index_dir)
    vectors = embed(queries, "query", store.model)          # one call for all of a finding's queries
    filters = {"doc": list(docs)} if docs is not None else None
    return [[hit["metadata"]["id"] for hit in store.search(vector, k=top_k, filters=filters)
             if not (docs is not None
                     and is_cross_border(hit["metadata"]["doc"], hit["metadata"]["article"]))
             and not in_excluded(hit["metadata"], excluded)]
            for vector in vectors]


def in_excluded(chunk: dict, excluded: frozenset) -> bool:
    """Whether this chunk is one of the scopes' (doc, article, paragraph) entries."""
    return (chunk["doc"], chunk["article"], chunk["paragraph"]) in excluded


def keyword_candidates(queries: list[str], template: str, top_k: int,
                       docs: tuple[str, ...] | None = None,
                       chunks: dict[str, dict] | None = None,
                       excluded: frozenset = frozenset()) -> list[list[str]]:
    """One ranked list of chunk ids per query, from BM25 over the same chunk texts.

    BM25 has no filter of its own, so when the scope is narrowed the whole ranking is read and the
    out-of-scope chunks are dropped before top_k is taken. Without that the keyword half would put
    back exactly what the vector half was told to leave out.
    """
    index = corpus_index(template)
    if docs is None and not excluded:
        return [[chunk_id for chunk_id, _ in index.search(query, top_k)] for query in queries]
    known = chunks if chunks is not None else {chunk["id"]: chunk for chunk in load_chunks()}
    return [[chunk_id for chunk_id, _ in index.search(query, None)
             if not (docs is not None
                     and is_cross_border(known[chunk_id]["doc"], known[chunk_id]["article"]))
             and not in_excluded(known[chunk_id], excluded)][:top_k]
            for query in queries]


def to_unit_range(scores: list[float]) -> list[float]:
    """Reranker scores on a 0-1 scale.

    Kanon already answers between 0 and 1 and is left untouched, so MIN_RELEVANCE keeps its
    meaning. A cross-encoder answers with a logit, which the logistic function maps into (0, 1).
    """
    if not scores or all(0.0 <= score <= 1.0 for score in scores):
        return list(scores)
    return [1.0 / (1.0 + math.exp(-score)) for score in scores]


def paragraphs_for(finding: Finding, queries: list[str], model: str | EmbeddingModel | None = None,
                   template: str = DOCUMENT_TEXT, index_dir: Path = INDEX_DIR,
                   reranker: str | None = AGENT3_RERANKER, top: int = AGENT3_TOP_PARAGRAPHS,
                   minimum: float = MIN_RELEVANCE, vector_top_k: int = AGENT3_VECTOR_TOP_K,
                   bm25_top_k: int = AGENT3_BM25_TOP_K,
                   against: str = AGENT3_RERANK_AGAINST,
                   excluded: frozenset = frozenset()) -> list[Match]:
    """The paragraphs that answer one finding, best first. An empty list means nothing was relevant."""
    if not queries:
        raise ValueError(f"no query was built for {finding.finding_ref!r}")
    chunks = {chunk["id"]: chunk for chunk in load_chunks()}

    docs = searchable_docs(finding)
    vector = vector_candidates(queries, model, template, index_dir, vector_top_k, docs, excluded)
    keyword = keyword_candidates(queries, template, bm25_top_k, docs, chunks, excluded)
    fused = rrf([ranking for ranking in vector + keyword if ranking], RRF_K)
    if not fused:
        return []

    found_by: dict[str, list[str]] = {}
    for query, ranking in zip(queries + queries, vector + keyword):
        for chunk_id in ranking:
            if query not in found_by.setdefault(chunk_id, []):
                found_by[chunk_id].append(query)

    candidates = [chunk_id for chunk_id, _ in fused]
    if reranker:
        query = rerank_text(finding, queries, against)
        scored = score_passages(query, {chunk_id: paragraph_text(chunks[chunk_id])
                                        for chunk_id in candidates}, reranker)
        order = sorted(candidates, key=lambda chunk_id: -scored[chunk_id])
        ranked = list(zip(order, to_unit_range([scored[chunk_id] for chunk_id in order])))
    else:
        # No reranker is the configured default (AGENT3_RERANKER), so this is not worth a warning
        # on every finding. relevance_score is then the fusion score: roughly 0.015 to 0.075, where
        # the number says how far two rankings agreed, not how well the article fits. MIN_RELEVANCE
        # is set on that scale.
        ranked = list(fused)

    matches = []
    for chunk_id, score in ranked[:top]:
        if score < minimum:
            continue
        chunk = chunks[chunk_id]
        matches.append(Match(chunk_id=chunk_id, doc=chunk["doc"], article=chunk["article"],
                             paragraph=chunk["paragraph"], title=chunk["title"] or "",
                             text=chunk["text"], relevance_score=round(float(score), 4),
                             found_by=found_by.get(chunk_id, [])))
    return matches


def paragraph_text(chunk: dict) -> str:
    """What the reranker reads for one paragraph: where it is, then the paragraph itself."""
    title = chunk["title"]
    where = display_name(chunk["doc"], chunk["article"])
    if chunk["paragraph"] is not None:
        where += f", Paragraph {chunk['paragraph']}"
    if title:
        where += f": {title}"
    return f"{where}\n{chunk['text']}"
