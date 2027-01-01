"""Tests for rag/agent3.py and rag/retrieve.py, on the fixtures in tests/fixtures/.

The checks the step asks for are about meaning — a transfer finding must reach the Transfer
Regulation, a retention answer must reach a retention article — so they run the real pipeline:
the embedding model, the FAISS index and the reranker. They call OpenAI, so they are opt-in:
marked live, they run only with --live (conftest.py), and skip when the key is missing.
Everything that can be checked without a key (the schema, what counts as unmatched, how a
citation is displayed) is tested with a fake reranker and the vectors the index already holds.

Run: pytest tests/test_agent3.py, and add --live for the tests that call OpenAI.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import zlib

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag import agent3, retrieve  # noqa: E402
from rag.agent3 import run_agent3, run_agent3_files, validate  # noqa: E402
from rag.config import AGENT3_SCHEMA  # noqa: E402
from rag.corpus import articles_by_key  # noqa: E402
from rag.corpus import load_chunks  # noqa: E402
from rag.config import EmbeddingModel  # noqa: E402
from rag.embeddings import Backend, embed_corpus, load_env  # noqa: E402
from rag import embeddings as embeddings_module, store as store_module  # noqa: E402
from rag.findings import LEGAL_BASIS_ARTICLES, Finding  # noqa: E402
from rag.store import save_index, store  # noqa: E402
from rag.query_builder import TEMPLATES  # noqa: E402
from rag.findings import load_json  # noqa: E402
from rag.query_builder import OpenAIQueryBuilder, RuleBasedQueryBuilder  # noqa: E402
from rag.retrieve import Match, is_cross_border, rerank_text, to_unit_range  # noqa: E402
from rag.store import index_paths, INDEX_DIR  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
AGENT1, AGENT2 = FIXTURES / "agent1_example.json", FIXTURES / "agent2_example.json"
APPROVED = FIXTURES / "preflight_clean_repo.json"


def keys_present() -> bool:
    """Only the embedding key. AGENT3_RERANKER is None, so no reranking key is needed or coming:
    requiring ISAACUS_API_KEY here skipped these tests on every machine, permanently."""
    load_env()
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


needs_key = pytest.mark.skipif(not keys_present(), reason="needs OPENAI_API_KEY for the embeddings")


def live(test):
    """A test that calls OpenAI: conftest.py runs it only with --live, and without the key it skips."""
    return pytest.mark.live(needs_key(test))


@pytest.fixture(scope="module")
def output() -> dict:
    """One real run over the step's own fixtures, shared by the checks below."""
    return run_agent3_files(AGENT1, AGENT2)


# --------------------------------------------------------------------------
# The checks the step asks for
# --------------------------------------------------------------------------

@live
def test_every_citation_and_every_related_article_exists(output):
    known = articles_by_key()
    assert output["legal_matches"], "the fixtures should match something"
    for entry in output["legal_matches"]:
        citation = entry["citation"]
        article = (citation["doc"], citation["article"])
        assert article in known, citation
        paragraphs = [c["paragraph"] for c in known[article]]
        assert citation["paragraph"] in paragraphs, (citation, paragraphs)
        assert citation["article"] != 1, "Article 1 is the glossary and is never retrieved"
        for partner in entry["related"]:
            assert (partner["doc"], partner["article"]) in known, partner
            assert partner["source"] == "cross_ref" and "relevance_score" not in partner


@live
def test_the_text_returned_is_the_whole_stored_paragraph(output):
    known = articles_by_key()
    for entry in output["legal_matches"]:
        citation = entry["citation"]
        chunk = next(c for c in known[(citation["doc"], citation["article"])]
                     if c["paragraph"] == citation["paragraph"])
        assert entry["text"] == chunk["text"], entry["display"]


@live
def test_a_cross_border_finding_reaches_the_transfer_regulation(output):
    for finding_ref in ("AWS_REGION=eu-west-1 at .env.example:3", "mixpanel at requirements.txt:8"):
        entries = [e for e in output["legal_matches"] if e["finding_ref"] == finding_ref]
        assert entries, f"{finding_ref} returned nothing"
        docs = {e["citation"]["doc"] for e in entries} | {
            p["doc"] for e in entries for p in e["related"]}
        assert "TRANSFER" in docs, f"{finding_ref} reached {docs}"


@live
def test_the_retention_answer_reaches_a_retention_article(output):
    entries = [e for e in output["legal_matches"]
               if e["finding_ref"] == "founder answer q2 (retention_period)"]
    assert entries, "the retention answer returned nothing"
    assert all(e["citation"]["doc"] in ("LAW", "IR") for e in entries)
    words = ("destroy", "retain", "retention", "no longer necessary", "period")
    text = " ".join(e["text"].lower() for e in entries)
    assert any(word in text for word in words), text[:200]


@live
@pytest.mark.parametrize("builder, expected", [(RuleBasedQueryBuilder(), "rules"),
                                               (OpenAIQueryBuilder(), "openai")])
def test_the_output_validates_with_query_rewriting_on_and_off(builder, expected):
    result = run_agent3(load_json(AGENT1), load_json(AGENT2), builder=builder)
    validate(result)                                   # raises if the shape is wrong
    assert result["legal_retrieval"]["query_builders"] == [expected]
    assert result["repo"]["commit_sha"] == "a3f9c21"       # the state's own
    assert result["legal_matches"] or result["legal_unmatched"]


@live
def test_the_approved_scan_needs_no_second_document():
    result = run_agent3_files(APPROVED)
    validate(result)
    searched = [point for point in result["legal_points"] if point["query_builder"] != "curated"]
    assert len(searched) + len(result["legal_unmatched"]) == 4
    assert [point["finding_ref"] for point in result["legal_points"]][-1] ==         "legal basis answered: consent", "the curated point is last, and rests on the answer"
    assert result["repo"]["commit_sha"] == "9ab5f6128c51139d07acb635fec9f91f6a986df0"


# --------------------------------------------------------------------------
# What can be checked without a key
# --------------------------------------------------------------------------

def test_the_schema_is_valid_json_schema_and_rejects_a_bad_output():
    import jsonschema

    schema = json.loads(Path(AGENT3_SCHEMA).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    empty = {"legal_points": [], "legal_matches": [], "legal_unmatched": [],
             "legal_definitions": [],
             "legal_retrieval": {"embedding_model": "m", "reranker": None}}
    validate(empty)
    point = {"finding_ref": "x", "kind": "k", "topic": "t", "evidence": [], "queries": ["q"]}
    for broken, message in (
        ({**empty, "legal_points": [{**point, "query_builder": "magic"}]}, "magic"),
        ({**empty, "legal_matches": [{"finding_ref": "x"}]}, "required"),
        ({k: v for k, v in empty.items() if k != "legal_retrieval"}, "required"),
        ({k: v for k, v in empty.items() if k != "legal_points"}, "required"),
    ):
        with pytest.raises(jsonschema.ValidationError, match=message):
            validate(broken)


def test_a_citation_with_a_paragraph_is_displayed_with_it():
    with_paragraph = Match("TRANSFER_7_1", "TRANSFER", 7, 1, "Risk Assessment", "t", 0.5, [])
    whole = Match("IR_10_0", "IR", 10, None, "Means of Communication", "t", 0.5, [])
    assert with_paragraph.display == "Transfer Regulation, Article 7(1)"
    assert whole.display == "Implementing Regulation, Article 10"
    assert with_paragraph.citation == {"doc": "TRANSFER", "article": 7, "paragraph": 1}


def test_scores_are_put_on_a_unit_scale_only_when_they_are_not_already():
    assert to_unit_range([0.9, 0.1, 0.0]) == [0.9, 0.1, 0.0]      # Kanon answers 0-1 already
    mapped = to_unit_range([2.0, -2.0])                            # a cross-encoder's logits
    assert 0.8 < mapped[0] < 1.0 and 0.0 < mapped[1] < 0.2


def test_the_rerank_text_follows_the_setting():
    from rag.findings import findings_from_files

    finding = findings_from_files(AGENT1, AGENT2)[3]               # the AWS storage hint
    queries = ["transfer of personal data outside the Kingdom"]
    assert rerank_text(finding, queries, "queries") == queries[0]
    evidence = rerank_text(finding, queries, "evidence")
    assert "eu-west-1" in evidence and "Ireland" in evidence       # the founder's answer is in it
    assert rerank_text(finding, queries, "evidence+queries") == evidence + "\n" + queries[0]
    with pytest.raises(ValueError, match="AGENT3_RERANK_AGAINST"):
        rerank_text(finding, queries, "something else")


def test_a_finding_with_no_query_is_refused():
    from rag.findings import Finding

    with pytest.raises(ValueError, match="no query"):
        retrieve.paragraphs_for(Finding("x at a.py:1", "personal_data_field", "identifier"), [])


def test_the_index_the_pipeline_searches_is_the_one_in_config():
    from rag.config import DEFAULT_EMBEDDING_MODEL, DOCUMENT_TEXT
    from rag.store import index_name

    vectors, meta, info = index_paths(index_name(DEFAULT_EMBEDDING_MODEL, DOCUMENT_TEXT), INDEX_DIR)
    assert vectors.is_file() and meta.is_file(), f"build it with python -m rag.store ({vectors.name})"
    assert json.loads(info.read_text(encoding="utf-8"))["document_text"] == DOCUMENT_TEXT


# --------------------------------------------------------------------------
# What each entry carries: the cross-references with their words, evidence once
# --------------------------------------------------------------------------

def test_a_related_article_arrives_with_the_text_of_every_paragraph():
    """A citation whose words have to be looked up is one a reader cannot read."""
    from rag.corpus import articles_by_key
    from rag.cross_refs import get_related
    from rag.findings import Finding

    doc, article = next(iter(get_related_articles_in_corpus()))
    articles = articles_by_key()
    match = Match(chunk_id=f"{doc}_{article}_1", doc=doc, article=article, paragraph=1,
                  title="", text="text", relevance_score=0.5, found_by=[])
    entry = agent3.entry_for(Finding("x at a.py:1", "personal_data_field", "identifier"),
                             match, set())
    assert entry["related"], f"{doc} {article} should have a cross-reference partner"
    for partner in entry["related"]:
        assert partner["paragraphs"], "the citation still says which paragraphs the partner has"
        stored = articles[(partner["doc"], partner["article"])]
        assert [(p["paragraph"], p["text"]) for p in partner["paragraphs"]] ==             [(c["paragraph"], c["text"]) for c in stored], "every paragraph, word for word as stored"
        assert partner["source"] == "cross_ref", "it came from the map, so it has no score"
        assert get_related(doc, article), "the partner came from the approved map"


def get_related_articles_in_corpus():
    """(doc, article) pairs that have an approved cross-reference partner."""
    from rag.cross_refs import CROSS_REFS

    return list(CROSS_REFS)


def two_real_matches() -> list:
    """Two Matches over paragraphs the corpus really holds, so no index or API key is needed."""
    known = articles_by_key()
    picked = []
    for (doc, article), chunks in known.items():
        if len(picked) == 2:
            break
        chunk = chunks[0]
        picked.append(Match(chunk_id=chunk["id"], doc=doc, article=article,
                            paragraph=chunk["paragraph"], title=chunk["title"] or "",
                            text=chunk["text"], relevance_score=0.9 - 0.1 * len(picked),
                            found_by=["q"]))
    return picked


@pytest.fixture()
def offline_output(monkeypatch) -> dict:
    """A whole run whose retrieval is stubbed: the real assembly, no index and no API key."""
    matches = two_real_matches()
    monkeypatch.setattr(agent3, "paragraphs_for", lambda finding, queries, **options: list(matches))
    return run_agent3(load_json(APPROVED), builder=RuleBasedQueryBuilder(), reranker=None)


def test_a_points_evidence_is_cited_once_not_once_per_paragraph(offline_output):
    for match in offline_output["legal_matches"]:
        assert "evidence" not in match, "the evidence is cited once, on the point"
    refs = [point["finding_ref"] for point in offline_output["legal_points"]]
    assert refs and len(refs) == len(set(refs)), "one legal_points entry per point"
    assert {m["finding_ref"] for m in offline_output["legal_matches"]} <= set(refs),         "every matched paragraph's finding_ref resolves in legal_points"


def test_a_matched_article_whose_finding_ref_resolves_to_nothing_is_refused():
    """An article Agent 4 cannot trace back to its evidence is worse than no article at all."""
    entry = {"id": "mdeadbeef0001", "finding_ref": "b.py:2", "rank": 1,
             "citation": {"doc": "LAW", "article": 5, "paragraph": 1},
             "display": "PDPL Law, Article 5(1)", "title": "", "text": "text", "lead_in": "",
             "relevance_score": 0.5, "related": []}
    output = {"legal_points": [{"finding_ref": "a.py:1", "kind": "k", "topic": "t",
                                "evidence": [], "queries": ["q"], "query_builder": "rules"}],
              "legal_matches": [entry], "legal_unmatched": [], "legal_definitions": [],
              "legal_retrieval": {"embedding_model": "m", "reranker": None}}
    with pytest.raises(ValueError, match="b.py:2"):
        validate(output)


def test_the_points_list_carries_its_citations_and_its_queries(offline_output):
    for point in offline_output["legal_points"]:
        assert set(point) == {"finding_ref", "kind", "topic", "evidence", "queries", "query_builder"}
    assert any(point["evidence"] for point in offline_output["legal_points"]),         "the scan's own lines are still cited"



# --------------------------------------------------------------------------
# What a finding's search may return: the Transfer Regulation is ruled out by facts
# --------------------------------------------------------------------------

class TransferHeavyBackend(Backend):
    """Ranks on the words the documents use, so a query naming a transfer pulls transfer articles."""

    exact_tokens = True

    def embed(self, texts, mode):
        words = ("transfer", "kingdom", "outside", "consent", "storage")
        # The last value only breaks ties: without it every chunk naming none of the words gets the
        # same vector, and store.check_index rightly refuses an index whose rows cannot be told apart.
        return np.array([[t.lower().count(word) + 0.1 for word in words]
                         + [zlib.crc32(t.encode("utf-8")) % 997 / 9970]
                         for t in texts], dtype=np.float32), None

    def count_tokens(self, texts):
        return [len(t.split()) for t in texts]


FAKE = EmbeddingModel(name="fake-agent3", provider="fake", model_id="fake", max_tokens=10_000)

# What the rewriter really wrote for clean_shop's GCP_REGION line. The data
# is in Dammam and the query says so, and it names the transfer instrument anyway.
REWRITER_NAMED_A_TRANSFER = ("Storage of Personal Data within the Kingdom in GCP me-central2 in "
                             "Dammam, including the requirements concerning Transfer outside the Kingdom.")


@pytest.fixture()
def fake_index(tmp_path, monkeypatch):
    """A real FAISS index over the real chunks, embedded by the fake backend: no API key needed."""
    monkeypatch.setitem(embeddings_module.BACKENDS, "fake", TransferHeavyBackend)
    monkeypatch.setattr(embeddings_module, "_LOADED", {})
    monkeypatch.setattr(store_module, "_STORES", {})
    embed_corpus(FAKE, load_chunks(), cache_dir=tmp_path, template="title")
    save_index(FAKE, "title", None, tmp_path, tmp_path)
    return tmp_path


def region_finding(status, detail=None):
    return Finding("GCP_REGION=me-central2 at .env.example:7", "storage_hint", "storage",
                   [{"signal": "GCP_REGION=me-central2", "source": ".env.example", "line": 7,
                     "implication": "",
                     "regions": [{"region": "me-central2", "provider": "gcp",
                                  "status": status, "detail": detail}]}])


def found_in(finding, index_dir):
    matches = retrieve.paragraphs_for(finding, [REWRITER_NAMED_A_TRANSFER], model=FAKE,
                                      template="title", index_dir=index_dir, reranker=None, minimum=0)
    assert matches, "the finding must still retrieve something"
    return {match.doc for match in matches}


def test_a_query_naming_a_transfer_cannot_reach_the_transfer_regulation_for_in_kingdom_data(fake_index):
    """A prompt cannot promise this; the search scope can. The rewriter wrote the query, not the rule."""
    assert found_in(region_finding("in_kingdom", "Dammam"), fake_index) <= {"LAW", "IR"}


def test_the_same_query_does_reach_the_transfer_regulation_when_the_data_leaves(fake_index):
    assert "TRANSFER" in found_in(region_finding("not_in_kingdom"), fake_index)


def match_on(doc: str, article: int, paragraph: int | None = None) -> Match:
    chunks = articles_by_key()[(doc, article)]
    chunk = next((c for c in chunks if c["paragraph"] == paragraph), chunks[0])
    return Match(chunk_id=chunk["id"], doc=doc, article=article, paragraph=chunk["paragraph"],
                 title=chunk["title"] or "", text=chunk["text"], relevance_score=0.5, found_by=["q"])


def test_a_cross_reference_cannot_put_the_transfer_regulation_back_for_in_kingdom_data():
    """The search scope rules the instrument out; the map must not walk it back in through related.

    LAW Article 29 is the only article the map links to the Transfer Regulation, and all three of
    its partners are Transfer articles, so for data in the Kingdom it is left with none.
    """
    entry = agent3.entry_for(region_finding("in_kingdom", "Dammam"), match_on("LAW", 29), set())

    assert entry["related"] == []


def test_a_cross_reference_outside_that_instrument_is_untouched_for_in_kingdom_data():
    """The scope drops the Transfer Regulation, not the map: LAW 5's partners are IR articles."""
    entry = agent3.entry_for(region_finding("in_kingdom", "Dammam"), match_on("LAW", 5), set())

    assert [partner["doc"] for partner in entry["related"]] == ["IR", "IR"]


def test_a_cross_reference_still_carries_the_transfer_regulation_when_the_data_leaves():
    entry = agent3.entry_for(region_finding("not_in_kingdom"), match_on("LAW", 29), set())

    assert any(partner["doc"] == "TRANSFER" for partner in entry["related"])


@pytest.mark.parametrize("doc, article, transfer", [
    ("TRANSFER", 2, True), ("TRANSFER", 7, True), ("TRANSFER", 9, True),
    ("LAW", 29, True),
    ("LAW", 13, False),     # the notice must say whether data is transferred: a duty either way
    ("LAW", 19, False),     # security during any transfer, not only one across the border
    ("LAW", 31, False), ("IR", 33, False),   # records of processing activities
    ("LAW", 2, False), ("LAW", 33, False),   # scope, and the authority's reach over foreign controllers
])
def test_only_the_two_instruments_wholly_about_leaving_the_kingdom_are_cross_border(doc, article, transfer):
    assert is_cross_border(doc, article) is transfer


def test_a_query_naming_a_transfer_cannot_reach_law_29_for_in_kingdom_data(fake_index):
    """Document scope alone never stopped this: Article 29 is the Law's own transfer article."""
    docs_and_articles = {(match.doc, match.article) for match in retrieve.paragraphs_for(
        region_finding("in_kingdom", "Dammam"), [REWRITER_NAMED_A_TRANSFER], model=FAKE,
        template="title", index_dir=fake_index, reranker=None, minimum=0)}

    assert ("LAW", 29) not in docs_and_articles
    assert all(doc != "TRANSFER" for doc, _ in docs_and_articles)


def test_the_same_query_still_reaches_law_29_when_the_data_leaves(fake_index):
    docs_and_articles = {(match.doc, match.article) for match in retrieve.paragraphs_for(
        region_finding("not_in_kingdom"), [REWRITER_NAMED_A_TRANSFER], model=FAKE,
        template="title", index_dir=fake_index, reranker=None, top=10, minimum=0)}

    assert ("LAW", 29) in docs_and_articles
    assert any(doc == "TRANSFER" for doc, _ in docs_and_articles)


# --------------------------------------------------------------------------
# A cited sub-paragraph travels with the sentence that makes it an obligation
# --------------------------------------------------------------------------

def entry_citing(doc: str, article: int, paragraph: int | None) -> dict:
    return agent3.entry_for(region_finding("not_in_kingdom"), match_on(doc, article, paragraph), set())


def test_a_cited_sub_paragraph_carries_its_articles_lead_in():
    """LAW 13(1) is "The legal basis for collecting their Personal Data." and nothing more.

    On its own it states no duty at all. The sentence that makes it one is a sibling chunk, and a
    citation Agent 4 cannot read is worse than no citation.
    """
    entry = entry_citing("LAW", 13, 1)

    assert entry["text"] == "The legal basis for collecting their Personal Data."
    assert entry["lead_in"].startswith("When collecting Personal Data directly from the Data Subject")


def test_an_article_with_no_lead_in_carries_an_empty_one():
    """LAW 29's paragraphs are numbered with no lead-in above them."""
    assert entry_citing("LAW", 29, 1)["lead_in"] == ""


def test_a_cited_lead_in_does_not_repeat_itself():
    assert entry_citing("LAW", 13, None)["lead_in"] == ""


# --------------------------------------------------------------------------
# What the relevance floor can and cannot do without a reranker
# --------------------------------------------------------------------------

def test_a_paragraph_only_one_ranking_saw_is_not_an_answer(fake_index):
    """Reciprocal rank fusion gives a single appearance at most 1/(RRF_K + 1), which is the floor.

    One query whose words the corpus does not use: BM25 returns nothing, so every candidate comes
    from the vector half alone and no two rankings agree on any of them.
    """
    matches = retrieve.paragraphs_for(region_finding("not_in_kingdom"), ["qqqqq zzzzz"], model=FAKE,
                                      template="title", index_dir=fake_index, reranker=None)

    assert matches == []


def test_a_finding_whose_candidates_all_fall_below_the_floor_is_reported_unmatched(fake_index, monkeypatch):
    monkeypatch.setattr(agent3, "queries_and_source",
                        lambda finding, builder: (["qqqqq zzzzz"], "rules"))
    monkeypatch.setattr(agent3, "paragraphs_for",
                        lambda finding, queries, **options: retrieve.paragraphs_for(
                            finding, queries, model=FAKE, template="title", index_dir=fake_index,
                            reranker=None))

    output = run_agent3(load_json(APPROVED), builder=RuleBasedQueryBuilder(), reranker=None)

    assert output["legal_unmatched"], "a point nothing agreed on must be reported, not answered"
    searched = [point for point in output["legal_points"] if point["query_builder"] != "curated"]
    assert searched == [], "nothing the search found cleared the floor"
    assert {match["finding_ref"] for match in output["legal_matches"]} ==         {"legal basis answered: consent"}, "only the curated point, which no floor applies to"


def test_the_floor_is_on_the_fusion_scale_not_the_rerankers(fake_index):
    """MIN_RELEVANCE was calibrated on Kanon's 0-1 output. The fusion score never reaches it."""
    from rag.config import MIN_RELEVANCE, RRF_K

    assert 1 / (RRF_K + 1) < MIN_RELEVANCE < 2 / (RRF_K + 1)


# --------------------------------------------------------------------------
# Asking for consent is a different question from withdrawing it
# --------------------------------------------------------------------------

def test_the_consent_template_asks_how_consent_is_obtained_not_how_it_is_withdrawn():
    """"no consent mechanism found" means none was ever asked for, which is Article 5, not 12."""
    template = TEMPLATES["consent"]

    assert "withdraw" not in template.lower()
    assert "obtain" in template.lower()


@live
def test_the_consent_template_reaches_the_articles_that_require_consent():
    articles = {(hit["metadata"]["doc"], hit["metadata"]["article"])
                for hit in store().search_text(TEMPLATES["consent"], k=3)}

    assert ("LAW", 5) in articles, articles          # consent is the rule
    assert ("IR", 11) in articles, articles          # how it is obtained, and when it must be explicit


@live
def test_the_legal_basis_template_reaches_the_ground_a_founder_can_actually_claim():
    """LAW 6(2) is contract_or_law, the basis broken_shop's founder chose, and nothing retrieved it."""
    hits = store().search_text(TEMPLATES["legal_basis"], k=5)

    assert any(hit["metadata"]["doc"] == "LAW" and hit["metadata"]["article"] == 6
               and hit["metadata"]["paragraph"] == 2 for hit in hits),         [(h["metadata"]["doc"], h["metadata"]["article"], h["metadata"]["paragraph"]) for h in hits]


# --------------------------------------------------------------------------
# Agent 3 appends to the state, the way Agents 1 and 2 do
# --------------------------------------------------------------------------

LEGAL_KEYS = ("legal_points", "legal_matches", "legal_unmatched", "legal_definitions",
              "legal_retrieval")


def test_the_five_keys_are_added_and_nothing_earlier_is_touched(offline_output):
    for key in LEGAL_KEYS:
        assert key in offline_output, key
    assert "findings" not in offline_output, "findings is Agent 4's"
    before = load_json(APPROVED)
    for key in before:
        assert offline_output[key] == before[key], f"{key} was changed"


def test_the_state_it_is_given_is_not_changed(monkeypatch):
    matches = two_real_matches()
    monkeypatch.setattr(agent3, "paragraphs_for", lambda finding, queries, **options: list(matches))
    state = load_json(APPROVED)

    run_agent3(state, builder=RuleBasedQueryBuilder(), reranker=None)

    assert not any(key in state for key in LEGAL_KEYS)


def test_a_state_that_already_has_them_is_refused(offline_output, monkeypatch):
    matches = two_real_matches()
    monkeypatch.setattr(agent3, "paragraphs_for", lambda finding, queries, **options: list(matches))

    with pytest.raises(ValueError, match="legal_"):
        run_agent3(offline_output, builder=RuleBasedQueryBuilder(), reranker=None)


def test_a_state_missing_an_earlier_agents_key_is_refused(monkeypatch):
    matches = two_real_matches()
    monkeypatch.setattr(agent3, "paragraphs_for", lambda finding, queries, **options: list(matches))
    short = {key: value for key, value in load_json(APPROVED).items() if key != "storage_hints"}

    with pytest.raises(ValueError, match="storage_hints"):
        run_agent3(short, builder=RuleBasedQueryBuilder(), reranker=None)


def test_every_point_cites_evidence_that_resolves(offline_output):
    from rag.pointers import unresolved

    for point in offline_output["legal_points"]:
        assert point["evidence"], point["finding_ref"]
        assert not unresolved(offline_output, point["evidence"]), point["finding_ref"]


def test_a_point_records_the_builder_that_wrote_its_own_queries(offline_output):
    for point in offline_output["legal_points"]:
        assert point["query_builder"] in ("openai", "rules", "curated")
        assert point["queries"] or point["query_builder"] == "curated"


def test_every_match_carries_a_stable_id_a_rank_and_no_copied_evidence(offline_output):
    matches = offline_output["legal_matches"]
    assert matches
    ids = [match["id"] for match in matches]
    assert len(ids) == len(set(ids)), "ids are unique"
    for match in matches:
        assert "evidence" not in match, "evidence lives on the point, cited once"
        assert match["rank"] >= 1
        assert match["finding_ref"] in {p["finding_ref"] for p in offline_output["legal_points"]}


def test_the_command_line_summary_prints_the_whole_run(offline_output, monkeypatch, capsys, tmp_path):
    """main()'s summary was the one path nothing covered, and removing the budget broke it there.

    It read `record` out of a line that also computed the selected ids, so taking the budget away
    took the binding with it and every run ended in NameError after printing its points. Retrieval
    is stubbed, so this exercises the printing and nothing else.
    """
    state = tmp_path / "state.json"
    state.write_text(json.dumps(load_json(APPROVED), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(agent3, "run_agent3_files", lambda *a, **k: offline_output)

    assert agent3.main([str(state)]) == 0

    printed = capsys.readouterr().out
    assert f"{len(offline_output['legal_points'])} point(s)" in printed
    assert "retrieval: " in printed and "queries " in printed
    for match in offline_output["legal_matches"]:
        assert match["display"] in printed


def test_legal_matches_is_the_whole_record_with_no_budget_fields(offline_output):
    """Token limits are not a constraint here, so nothing names a subset of legal_matches.

    A viewer who sees "selected: 29" beside 57 paragraphs concludes that only 29 count, when
    Agent 4 reads every one. The fields are gone rather than documented away.
    """
    retrieval = offline_output["legal_retrieval"]

    assert not {"selected", "context_tokens", "dropped_for_context"} & set(retrieval)
    assert retrieval["embedding_model"] and retrieval["top_paragraphs"]   # the rest is untouched
    assert offline_output["legal_matches"]


# --------------------------------------------------------------------------
# Two scopes at paragraph level: the regulator's own powers, and Public Entities
# --------------------------------------------------------------------------

def tagged_authority() -> set:
    return {(c["doc"], c["article"], c["paragraph"]) for c in load_chunks() if c["kind"] == "authority"}


def test_the_authority_list_is_the_tag_minus_the_penalties_that_fall_on_the_controller():
    """The corpus tags these chunks; the tag is not the filter, and this says exactly where it differs.

    kind="authority" also covers five chunks whose penalty lands on the violator -- the criminal
    penalty for disclosing Sensitive Data, its doubling on recidivism, the general fine, the
    confiscation of what the violation earned, and publishing the judgment at the violator's
    expense. A founder needs all five, so they stay searchable. If a rebuilt corpus moves that
    line, this fails rather than quietly changing what Agent 3 can find.
    """
    assert set(retrieve.AUTHORITY_CHUNKS) | set(retrieve.AUTHORITY_TAGGED_BUT_KEPT) == tagged_authority()
    assert not set(retrieve.AUTHORITY_CHUNKS) & set(retrieve.AUTHORITY_TAGGED_BUT_KEPT)
    assert set(retrieve.AUTHORITY_TAGGED_BUT_KEPT) == {("LAW", 35, 1), ("LAW", 35, 4),
                                                       ("LAW", 36, 1), ("LAW", 38, 1), ("LAW", 38, 2)}


def test_every_scoped_chunk_names_a_paragraph_that_really_exists():
    """A typo in any hand list would silently exclude nothing at all."""
    real = {(c["doc"], c["article"], c["paragraph"]) for c in load_chunks()}

    for chunk in retrieve.AUTHORITY_CHUNKS + retrieve.PUBLIC_ENTITY_CHUNKS + retrieve.SCOPE_CHUNKS:
        assert chunk in real, chunk


def test_the_regulators_own_powers_are_out_of_scope_whatever_the_founder_answered():
    """Unconditional: no answer can make the Competent Authority's licensing or complaints apply."""
    for answered in (None, "", "consent", "public_entity", "not_sure"):
        assert set(retrieve.AUTHORITY_CHUNKS) <= retrieve.out_of_scope(answered), answered


# --------------------------------------------------------------------------
# A third scope: articles that only state the Law's scope or application
# --------------------------------------------------------------------------

def tagged(kind: str) -> set:
    return {(c["doc"], c["article"], c["paragraph"]) for c in load_chunks() if c["kind"] == kind}


def test_the_application_list_is_the_procedural_tag_minus_what_still_binds_the_controller():
    """The corpus tags scope statements "procedural", along with much that a controller does owe or
    can use -- the Data Subject's complaint, the violator's appeal, "the Regulations shall set out".
    The tag is not the filter, and this pins exactly where the hand list departs from it, so a
    rebuilt corpus that moves the line fails rather than quietly changing what Agent 3 can find.
    """
    procedural_in_scope = set(retrieve.SCOPE_CHUNKS) - set(retrieve.SCOPE_TAGGED_DEFINITION)

    assert procedural_in_scope | set(retrieve.PROCEDURAL_KEPT) == tagged("procedural")
    assert not procedural_in_scope & set(retrieve.PROCEDURAL_KEPT)
    assert set(retrieve.SCOPE_TAGGED_DEFINITION) <= tagged("definition")
    assert set(retrieve.SCOPE_TAGGED_DEFINITION) <= set(retrieve.SCOPE_CHUNKS)


def test_no_scope_statement_is_an_obligation():
    """The whole point: none of these is a duty a point can be judged against."""
    assert not set(retrieve.SCOPE_CHUNKS) & tagged("obligation")


def test_the_laws_scope_is_out_of_scope_whatever_the_founder_answered():
    """Unconditional, like the authority set. LAW 2(1) is the one Agent 4 kept getting back."""
    for answered in (None, "", "consent", "contract_or_law", "public_entity", "not_sure"):
        scope = retrieve.out_of_scope(answered)
        assert set(retrieve.SCOPE_CHUNKS) <= scope, answered
        assert ("LAW", 2, 1) in scope


def test_the_three_hand_lists_do_not_overlap():
    lists = (set(retrieve.AUTHORITY_CHUNKS), set(retrieve.PUBLIC_ENTITY_CHUNKS), set(retrieve.SCOPE_CHUNKS))
    for index, one in enumerate(lists):
        for other in lists[index + 1:]:
            assert not one & other


def test_the_application_scope_is_recorded_beside_the_others():
    record = retrieve.scope_record("consent")

    assert set(record) == {"authority_scope", "application_scope", "public_entity_scope"}
    assert record["application_scope"]["chunks"] == [list(chunk) for chunk in retrieve.SCOPE_CHUNKS]
    assert "Agent 4" in record["application_scope"]["added"]
    assert "never a duty" in record["application_scope"]["rule"]


@pytest.mark.parametrize("basis, excluded", [
    ("contract_or_law", True), ("consent", True), ("legitimate_interest", True),
    ("none_apply", True), ("not_sure", True),
    ("public_entity", False),          # the one answer that keeps them in scope
    (None, False), ("", False),        # unanswered stays liberal, like the cross-border scope
])
def test_the_public_entity_articles_follow_the_founders_own_legal_basis(basis, excluded):
    scope = retrieve.out_of_scope(basis)

    assert (set(retrieve.PUBLIC_ENTITY_CHUNKS) <= scope) is excluded
    assert (("LAW", 10, 3) in scope) is excluded          # the one that kept turning up


def test_a_public_entity_paragraph_is_dropped_without_its_article():
    """LAW 10(3) goes; LAW 10(1) and (2) bind a private controller and stay."""
    scope = retrieve.out_of_scope("contract_or_law")

    assert ("LAW", 10, 3) in scope
    assert ("LAW", 10, 1) not in scope and ("LAW", 10, 2) not in scope
    assert ("IR", 32, 4) in scope and ("IR", 32, 1) not in scope   # the DPO duty itself stays


def test_neither_search_half_can_return_an_out_of_scope_paragraph(fake_index):
    """Both halves filter, or the keyword half puts back what the vector half was told to leave out."""
    scope = retrieve.out_of_scope("contract_or_law")
    query = "Public Entity processing for public interest or security purposes, and the Competent " \
            "Authority's licensing and complaint powers"

    vector = retrieve.vector_candidates([query], FAKE, "title", fake_index, 60, None, scope)
    keyword = retrieve.keyword_candidates([query], "title", 60, None, None, scope)

    known = {chunk["id"]: chunk for chunk in load_chunks()}
    for ranking in vector + keyword:
        assert ranking, "the scope must narrow the search, not empty it"
        for chunk_id in ranking:
            chunk = known[chunk_id]
            assert (chunk["doc"], chunk["article"], chunk["paragraph"]) not in scope, chunk_id


def test_a_cross_reference_cannot_walk_an_out_of_scope_paragraph_back_in():
    """The map is article-level, so without this it returns LAW 10 whole, paragraph (3) included."""
    from rag.cross_refs import get_related

    partners = get_related("IR", 15)
    assert ("LAW", 10) in partners, "IR 15's partner is the article this is about"
    scope = retrieve.out_of_scope("contract_or_law")

    entry = agent3.entry_for(Finding("x at a.py:1", "personal_data_field", "identifier"),
                             match_on("IR", 15, 1), set(), 1, scope)

    [law10] = [p for p in entry["related"] if (p["doc"], p["article"]) == ("LAW", 10)]
    assert 3 not in [p["paragraph"] for p in law10["paragraphs"]], "the Public Entity exemption"
    assert 1 in [p["paragraph"] for p in law10["paragraphs"]], "the rest of the article stays"


def test_a_partner_whose_every_paragraph_is_out_of_scope_is_dropped_whole():
    """IR 34 is one chunk and all of it is the Competent Authority's; an empty partner is no citation."""
    scope = frozenset({("IR", 21, None)})

    kept = agent3.entry_for(Finding("x at a.py:1", "personal_data_field", "identifier"),
                            match_on("IR", 21), set(), 1, frozenset())
    dropped = agent3.entry_for(Finding("x at a.py:1", "personal_data_field", "identifier"),
                               match_on("IR", 15, 1), set(), 1, scope)

    assert kept["citation"]["article"] == 21
    assert not [p for p in dropped["related"] if (p["doc"], p["article"]) == ("IR", 21)]


def test_both_scopes_are_recorded_with_the_rule_that_decided_them():
    applied = retrieve.scope_record("contract_or_law")
    kept = retrieve.scope_record("public_entity")
    unanswered = retrieve.scope_record(None)

    assert "always excluded" in applied["authority_scope"]["rule"]
    assert applied["authority_scope"]["chunks"] == kept["authority_scope"]["chunks"] != []
    assert applied["public_entity_scope"]["applied"] is True
    assert applied["public_entity_scope"]["legal_basis"] == "contract_or_law"
    assert applied["public_entity_scope"]["chunks"]
    assert kept["public_entity_scope"]["applied"] is False and not kept["public_entity_scope"]["chunks"]
    assert unanswered["public_entity_scope"]["applied"] is False


# --------------------------------------------------------------------------
# The founder's legal basis, checked against its own article
# --------------------------------------------------------------------------

def answered_basis(choice: str) -> dict:
    """The approved state with its legal_basis answer replaced."""
    state = load_json(APPROVED)
    for answer in state["answers"]:
        for part in answer["parts"]:
            if part["part_id"] == "legal_basis":
                part.update(status="answered", choice=choice)
    return state


@pytest.mark.parametrize("choice, expected", [
    ("consent", [("LAW", 5, 1), ("IR", 11, 1)]),
    ("contract_or_law", [("LAW", 6, 2)]),
    ("users_interest", [("LAW", 6, 1), ("IR", 14, None)]),
    ("legitimate_interest", [("LAW", 6, 4), ("IR", 16, 1), ("IR", 16, 3)]),
    ("public_entity", [("LAW", 6, 3)]),
    ("none_apply", [("LAW", 5, 1)]),          # consent is the rule when no other ground applies
    ("not_sure", [("LAW", 5, 1)]),
])
def test_every_legal_basis_answer_brings_its_own_article(choice, expected):
    point, entries = agent3.curated_basis(answered_basis(choice), frozenset())

    assert point["finding_ref"] == f"legal basis answered: {choice}"
    assert [(e["citation"]["doc"], e["citation"]["article"], e["citation"]["paragraph"])
            for e in entries] == expected
    assert [e["rank"] for e in entries] == list(range(1, len(expected) + 1))
    for entry in entries:
        assert entry["text"], "the words, not just the citation"


def test_a_curated_point_says_it_was_not_searched():
    """Three independent marks, so nothing reads a curated article as a retrieved one."""
    point, entries = agent3.curated_basis(answered_basis("contract_or_law"), frozenset())

    assert point["query_builder"] == "curated" and point["queries"] == []
    for entry in entries:
        assert entry["found_by"] == ["curated"]
        assert entry["relevance_score"] is None, "nothing ranked it, so it has no score"


def test_a_curated_point_cites_the_answer_it_rests_on():
    from rag.pointers import resolve, unresolved

    state = answered_basis("legitimate_interest")

    point, _ = agent3.curated_basis(state, frozenset())

    pointer = point["evidence"][0]
    assert pointer == {"key": "answers", "index": 2, "part_id": "legal_basis"}
    assert not unresolved(state, point["evidence"])
    assert resolve(state, pointer)["choice"] == "legitimate_interest"


def test_no_legal_basis_answer_means_no_curated_point():
    """Unanswered is its own case: it guesses no ground, as it excludes no Public Entity article."""
    state = load_json(APPROVED)
    for answer in state["answers"]:
        for part in answer["parts"]:
            if part["part_id"] == "legal_basis":
                part.update(status="unanswered", choice="")

    assert agent3.curated_basis(state, frozenset()) == (None, [])
    assert retrieve.out_of_scope(None).isdisjoint(retrieve.PUBLIC_ENTITY_CHUNKS)


def test_the_curated_articles_all_exist_in_the_corpus():
    """The mapping was read against data/chunks.jsonl by hand; this keeps it read."""
    real = {(c["doc"], c["article"], c["paragraph"]) for c in load_chunks()}

    for choice, articles in LEGAL_BASIS_ARTICLES.items():
        assert articles, choice
        for key in articles:
            assert key in real, (choice, key)


def test_law_6_paragraphs_carry_the_sentence_that_makes_them_a_ground():
    """"If the Processing is pursuant to another law" is not a rule until Article 6's opening is read."""
    _, entries = agent3.curated_basis(answered_basis("contract_or_law"), frozenset())

    [entry] = entries
    assert entry["lead_in"].startswith("In the following cases, Processing of Personal Data shall not")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))


# --------------------------------------------------------------------------
# The consent evidence and the consent answers reach the points that turn on them
# --------------------------------------------------------------------------

STATES = ROOT / "tests" / "fixtures" / "states"


def preflight_state(repo: str) -> dict:
    return json.loads((STATES / f"{repo}.preflight.json").read_text(encoding="utf-8"))


def test_the_curated_consent_point_cites_the_lines_that_show_consent():
    """Shown the answer alone, the Judge said "the evidence contains only the founder's answer" in every one of
    five runs. The checkbox, the server check and the stored record are what a claim of consent is judged on."""
    from rag import pointers
    from rag.agent3 import curated_basis
    state = preflight_state("clean_shop")

    point, entries = curated_basis(state, frozenset())

    assert point["finding_ref"] == "legal basis answered: consent"
    assert point["evidence"][:2] == [{"key": "answers", "index": 1, "part_id": "legal_basis"},
                                     {"key": "answers", "index": 1, "part_id": "purpose_of_processing"}]
    cited = [pointers.resolve(state, pointer) for pointer in point["evidence"][2:]]
    assert {line["kind"] for line in cited} == {"ui_prompt", "server_check", "storage"}
    assert all(pointer["key"] == "consent_signals.evidence" for pointer in point["evidence"][2:])
    assert pointers.unresolved(state, point["evidence"]) == []


def test_a_contract_basis_point_cites_the_answer_and_the_purpose_it_is_claimed_for():
    """The purpose follows the answer, so a basis is weighed against the uses it is claimed for, the health data its
    purpose names among them; no consent lines, as the basis is a contract."""
    from rag import pointers
    from rag.agent3 import curated_basis
    state = preflight_state("broken_shop")

    point, _ = curated_basis(state, frozenset())

    assert point["finding_ref"] == "legal basis answered: contract_or_law"
    assert point["evidence"] == [{"key": "answers", "index": 4, "part_id": "legal_basis"},
                                 {"key": "answers", "index": 4, "part_id": "purpose_of_processing"}]
    assert "product analytics" in pointers.resolve(state, point["evidence"][1])["text"]


def test_a_purpose_the_founder_skipped_is_not_cited():
    from rag.agent3 import curated_basis
    state = preflight_state("broken_shop")
    for answer in state["answers"]:
        for part in answer["parts"]:
            if part["part_id"] == "purpose_of_processing":
                part.update(status="unanswered", text="")

    point, _ = curated_basis(state, frozenset())

    assert point["evidence"] == [{"key": "answers", "index": 4, "part_id": "legal_basis"}]


def test_the_consent_point_carries_the_founders_three_consent_answers():
    """The point that exists because consent was not found carries "not asked, not checked, not stored" beside it.
    The field points keep them too."""
    from rag import pointers
    from rag.agent3 import point_for
    from rag.findings import NO_CONSENT_REF, build_findings
    state = preflight_state("broken_shop")

    findings = {f.finding_ref: f for f in build_findings(state)}
    consent = findings[NO_CONSENT_REF]

    assert [a["id"] for a in consent.answers] == ["consent_mechanism.ui_prompt", "consent_mechanism.server_check",
                                                  "consent_mechanism.storage"]
    point = point_for(consent, [], "openai")
    assert point["evidence"][0] == {"key": "consent_signals"}
    assert [p["part_id"] for p in point["evidence"][1:]] == ["ui_prompt", "server_check", "storage"]
    assert pointers.unresolved(state, point["evidence"]) == []
    email = findings["email at models/user.py:10"]
    assert "consent_mechanism.ui_prompt" in [a["id"] for a in email.answers]     # still there too


def test_a_repo_where_consent_was_found_has_no_consent_point_to_attach_to():
    from rag.findings import NO_CONSENT_REF, build_findings
    state = preflight_state("clean_shop")

    assert NO_CONSENT_REF not in {f.finding_ref for f in build_findings(state)}
