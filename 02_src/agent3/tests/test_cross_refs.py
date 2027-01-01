"""Tests for rag/cross_refs.py and the reference finder behind it.

Needs data/chunks.jsonl, so run data_preparation.py first. Run: pytest tests/test_cross_refs.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag.corpus import articles_by_key  # noqa: E402
from rag.cross_refs import (  # noqa: E402
    CROSS_REFS,
    CrossRefError,
    duplicate_keys,
    get_related,
    get_related_with_text,
    missing_explicit_references,
    validate_cross_refs,
)
from rag.references import find_references  # noqa: E402

APPROVED_PAIRS = [(key, target) for key, targets in CROSS_REFS.items() for target in targets]

# A made-up map of real articles, so the lookups are tested even before any pair is approved.
SAMPLE = {
    ("LAW", 29): [("TRANSFER", 4), ("TRANSFER", 7)],
    ("IR", 25): [("TRANSFER", 7)],
}


# --------------------------------------------------------------------------
# The approved map
# --------------------------------------------------------------------------

def test_approved_map_is_valid():
    validate_cross_refs()


@pytest.mark.parametrize("key, target", APPROVED_PAIRS,
                         ids=[f"{k[0]}_{k[1]}-{t[0]}_{t[1]}" for k, t in APPROVED_PAIRS])
def test_approved_pair_works_in_both_directions(key, target):
    assert target in get_related(*key)
    assert key in get_related(*target)
    for article, partner in ((key, target), (target, key)):
        related = {(r["doc"], r["article"]): r for r in get_related_with_text(*article)}
        assert partner in related
        assert related[partner]["paragraphs"]
        assert all(p["text"] for p in related[partner]["paragraphs"])
        assert related[partner]["source"] == "cross_ref"


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------

def test_related_works_backwards_and_in_document_order():
    assert get_related("TRANSFER", 7, SAMPLE) == [("LAW", 29), ("IR", 25)]


def test_related_is_one_hop_only():
    # LAW 29 -> TRANSFER 7 -> IR 25 must not pull IR 25 in for LAW 29.
    assert get_related("LAW", 29, SAMPLE) == [("TRANSFER", 4), ("TRANSFER", 7)]


def test_related_deduplicates_and_excludes_the_article_itself():
    both_ways = {("LAW", 29): [("TRANSFER", 7)], ("TRANSFER", 7): [("LAW", 29)]}
    assert get_related("TRANSFER", 7, both_ways) == [("LAW", 29)]
    assert get_related("LAW", 3, SAMPLE) == []


@pytest.mark.parametrize("doc", ["Law", "law", "GDPR"])
def test_unknown_document_code_is_an_error_not_an_empty_result(doc):
    with pytest.raises(ValueError, match="unknown document"):
        get_related(doc, 29)
    with pytest.raises(ValueError, match="unknown document"):
        get_related_with_text(doc, 29)


def test_related_with_text_returns_every_paragraph_of_the_partner():
    [partner] = get_related_with_text("TRANSFER", 4, SAMPLE)
    chunks = articles_by_key()[("LAW", 29)]
    assert partner == {
        "doc": "LAW",
        "article": 29,
        "display": "PDPL Law, Article 29",
        "title": chunks[0]["title"],
        "paragraphs": [{"paragraph": c["paragraph"], "text": c["text"]} for c in chunks],
        "source": "cross_ref",
    }
    assert [p["paragraph"] for p in partner["paragraphs"]] == [1, 2, 3, 4]


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

@pytest.mark.parametrize("bad_map, message", [
    ({("LAW", 1): [("IR", 2)]}, "glossary"),
    ({("LAW", 29): [("IR", 1)]}, "glossary"),
    ({("LAW", 29): [("LAW", 29)]}, "linked to itself"),
    ({("LAW", 29): [("TRANSFER", 4), ("TRANSFER", 4)]}, "2 times"),
    ({("LAW", 29): [("TRANSFER", 4)], ("TRANSFER", 4): [("LAW", 29)]}, "listed twice"),
    ({("GDPR", 5): [("LAW", 29)]}, "unknown document"),
    ({("LAW", 99): [("IR", 2)]}, "no such article"),
    ({("LAW", "29"): [("IR", 2)]}, "tuple"),
    ({("LAW", 29): ("TRANSFER", 4)}, "must be a list"),
])
def test_validation_rejects(bad_map, message):
    with pytest.raises(CrossRefError, match=message):
        validate_cross_refs(bad_map)


@pytest.mark.parametrize("bad_not_linked, message", [
    ([(("LAW", 1), ("IR", 2))], "glossary"),
    ([(("LAW", 8), ("LAW", 8))], "with itself"),
    ([(("LAW", 8), ("TRANSFER", 5)), (("TRANSFER", 5), ("LAW", 8))], "twice"),
    ([(("LAW", 29), ("TRANSFER", 4))], "both CROSS_REFS and NOT_LINKED"),
    ([("LAW", 8)], "must be a pair"),
])
def test_validation_rejects_bad_not_linked(bad_not_linked, message):
    with pytest.raises(CrossRefError, match=message):
        validate_cross_refs(SAMPLE, bad_not_linked)


def test_validation_warns_about_size_and_missing_explicit_references():
    found = validate_cross_refs(SAMPLE, [])
    assert any("3 pairs" in w for w in found)
    assert any("explicitly referenced" in w for w in found)


def test_not_linked_pairs_are_no_longer_reported_as_missing():
    missing = {frozenset({(r.source_doc, r.source_article), (r.target_doc, r.target_article)})
               for r in missing_explicit_references(SAMPLE, [])}
    rejected = (("LAW", 8), ("TRANSFER", 5))
    assert frozenset(rejected) in missing
    now_missing = {frozenset({(r.source_doc, r.source_article), (r.target_doc, r.target_article)})
                   for r in missing_explicit_references(SAMPLE, [rejected])}
    assert now_missing == missing - {frozenset(rejected)}


def test_repeated_key_is_detected_but_commented_lines_are_not():
    source = 'CROSS_REFS = {\n    ("LAW", 29): [("TRANSFER", 4)],\n    ("LAW", 29): [("TRANSFER", 7)],\n}\n'
    assert duplicate_keys(source) == [("LAW", 29)]
    commented = 'CROSS_REFS = {\n    # ("LAW", 29): [("TRANSFER", 4)],\n    # ("LAW", 29): [("TRANSFER", 7)],\n}\n'
    assert duplicate_keys(commented) == []


# --------------------------------------------------------------------------
# Reference finder
# --------------------------------------------------------------------------

def _refs(doc: str, article: int, text: str) -> list[tuple]:
    chunk = {"id": f"{doc}_{article}_0", "doc": doc, "article": article, "text": text}
    return [(r.target_doc, r.target_article, r.method) for r in find_references([chunk])]


def test_reference_names_the_law_and_the_implementing_regulation():
    text = ("Without prejudice to the provisions of Articles (8) and (15) of the Law and Article (17) "
            "of the Implementing Regulations, the Law and Regulations shall apply.")
    assert _refs("TRANSFER", 5, text) == [("LAW", 8, "explicit"), ("LAW", 15, "explicit"), ("IR", 17, "explicit")]


def test_reference_shares_the_document_named_after_the_next_one():
    text = "Without prejudice to the provisions of Article (35) and Paragraph (1) of Article (36) of this Law, the"
    assert _refs("LAW", 39, text) == [("LAW", 35, "explicit"), ("LAW", 36, "explicit")]


def test_this_regulation_means_the_current_document():
    assert _refs("IR", 33, "where required in accordance with Article (32) of this Regulation.") == [
        ("IR", 32, "explicit")]


def test_the_regulation_is_ambiguous_not_guessed():
    assert _refs("TRANSFER", 6, "the cases stipulated in Article (4) of the Regulation shall apply") == [
        (None, 4, "ambiguous")]


def test_self_references_and_article_1_are_skipped():
    assert _refs("LAW", 29, "Paragraph (2) of this Article shall not apply") == []
    assert _refs("IR", 1, "meanings assigned to them in Article (1) of the Personal Data Protection Law") == []


if __name__ == "__main__":
    # Running this file directly (an editor's Run button) hands it to pytest.
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
