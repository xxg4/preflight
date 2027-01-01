"""Hand-approved links between articles that belong together.

When retrieval finds one article, its partner in another document usually has
to come too: a LAW article and the IR article that implements it, or LAW
Article 29 and the TRANSFER articles that detail it. Search can't be trusted to
find both, so the pairs are listed here by hand.

To approve a pair:
  1. Run `python scripts/suggest_cross_refs.py` and read data/cross_ref_candidates.csv.
  2. Uncomment its line in CROSS_REFS below. Pairs from title_match or ambiguous
     candidates are in the CSV only; type those in yourself.
  3. Add one short comment above the line saying why the articles belong together.
  4. Run `pytest tests/test_cross_refs.py`.

A reference you review and decide not to link goes in NOT_LINKED, so the import
warning only reports references nobody has reviewed yet.

Links are at article level: retrieval returns whole paragraphs and Agent 4 picks
what applies. Each key may appear only once; to give an article several
partners, put them in one list: ("LAW", 29): [("TRANSFER", 4), ("TRANSFER", 7)].
The map is checked when this module is imported, and a mistake stops the import.
"""

from __future__ import annotations

import ast
import sys
import warnings
from collections import Counter, defaultdict
from pathlib import Path

if not __package__:
    # Run as a file (an editor's Run button) rather than `python -m rag.cross_refs`:
    # Python then only looks inside rag/, so add the project folder to find `rag`.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag.corpus import CHUNKS_PATH, articles_by_key, display_name, doc_order, load_chunks
from rag.glossary import GLOSSARY_ARTICLE
from rag.references import Reference, find_references

CROSS_REFS: dict[tuple[str, int], list[tuple[str, int]]] = {
    # Approved pairs go here, each with a short comment above it saying why.
    # IR 2 defines the personal or family use that LAW 2 leaves to the Regulations.
    ("LAW", 2): [("IR", 2)],
    # IR 4 details the right to be informed and IR 6 the right to a copy, both listed in LAW 4.
    ("LAW", 4): [("IR", 4), ("IR", 6)],
    # IR 11 and IR 12 set the consent conditions and withdrawal that LAW 5 leaves to the Regulations.
    ("LAW", 5): [("IR", 11), ("IR", 12)],
    # IR 16 details the legitimate-interest case in LAW 6(4).
    ("LAW", 6): [("IR", 16)],
    # IR 17 details how Controllers choose and oversee Processors, as LAW 8 requires.
    ("LAW", 8): [("IR", 17)],
    # LAW 9 limits the right of access that IR 5 details.
    ("LAW", 9): [("IR", 5)],
    # IR 15 (collection from third parties) and IR 18 (other purposes) implement LAW 10's exceptions.
    ("LAW", 10): [("IR", 15), ("IR", 18)],
    # IR 19 details the data minimisation required by LAW 11.
    ("LAW", 11): [("IR", 19)],
    # IR 4 lists what the Data Subject must be told at collection, as LAW 13 requires.
    ("LAW", 13): [("IR", 4)],
    # IR 20 sets the conditions for the disclosures LAW 15 allows.
    ("LAW", 15): [("IR", 20)],
    # IR 22 defines the types and steps of correction referred to in LAW 17.
    ("LAW", 17): [("IR", 22)],
    # IR 8 details when and how Personal Data is destroyed under LAW 18.
    ("LAW", 18): [("IR", 8)],
    # IR 23 details the security measures required by LAW 19.
    ("LAW", 19): [("IR", 23)],
    # IR 24 sets the breach notification steps and 72-hour deadline for LAW 20.
    ("LAW", 20): [("IR", 24)],
    # IR 3 sets the deadline and steps for answering the requests in LAW 21.
    ("LAW", 21): [("IR", 3)],
    # IR 25 lists what the impact assessment in LAW 22 must contain.
    ("LAW", 22): [("IR", 25)],
    # IR 26 sets the Health Data controls that LAW 23 leaves to the Regulations.
    ("LAW", 23): [("IR", 26)],
    # IR 27 sets the Credit Data controls that LAW 24 leaves to the Regulations.
    ("LAW", 24): [("IR", 27)],
    # IR 28 sets the consent conditions for the advertising and awareness material in LAW 25.
    ("LAW", 25): [("IR", 28)],
    # IR 29 details direct marketing under LAW 26.
    ("LAW", 26): [("IR", 29)],
    # IR 30 sets the conditions for scientific, research and statistical processing in LAW 27.
    ("LAW", 27): [("IR", 30)],
    # IR 31 details the ban on copying official documents in LAW 28.
    ("LAW", 28): [("IR", 31)],
    # TRANSFER 2, 4 and 7 detail the purposes, exemptions and risk assessment for transfers under LAW 29.
    ("LAW", 29): [("TRANSFER", 2), ("TRANSFER", 4), ("TRANSFER", 7)],
    # IR 32 sets when a data protection officer must be appointed, which LAW 30 leaves to the Regulations.
    ("LAW", 30): [("IR", 32)],
    # IR 33 lists what the records of processing activities in LAW 31 must contain.
    ("LAW", 31): [("IR", 33)],
    # IR 35 and IR 36 set the licensing rules for accreditation and audit bodies in LAW 33.
    ("LAW", 33): [("IR", 35), ("IR", 36)],
    # IR 37 sets the procedure for the complaints in LAW 34.
    ("LAW", 34): [("IR", 37)],
    # LAW 35 (disclosing Sensitive Data) and LAW 36 (every other violation) together set the penalties.
    ("LAW", 35): [("LAW", 36)],

    # Candidates from scripts/suggest_cross_refs.py: uncomment the ones you approve and move them above.
    # Two uncommented lines with the same key must be merged into one list, e.g.
    # ("LAW", 29): [("TRANSFER", 2), ("TRANSFER", 4)]. The import check stops if a key is repeated.

    # --- Candidates between documents (explicit references) ---
    # ("LAW", 2): [("IR", 2)],         # explicit (IR 2): "Personal or family use, as referred to in Article 2 of the Law, means that an individual…"
    # ("LAW", 4): [("IR", 4)],         # explicit (IR 4): "…Explanation about Data Subject's rights, as stipulated in Article (4) of the Law and the mechanisms for…"
    # ("LAW", 4): [("IR", 6)],         # explicit (IR 6): "Subject to the provisions of Article (4) of the Law, the Data Subject shall have the…"
    # ("LAW", 6): [("IR", 16)],        # explicit (IR 16): "According to the provisions of paragraph (4) of Article (6) of the Law, before Processing Personal Data…"
    # ("LAW", 7): [("IR", 11)],        # explicit (IR 11): "…and obtaining consent shall comply with the provisions of Article (7) of the Law."
    # ("LAW", 8): [("TRANSFER", 5)],   # explicit (TRANSFER 5): "Without prejudice to the provisions of Articles (8) and (15) of the Law and Article (17) of the…"
    # ("LAW", 9): [("IR", 5)],         # explicit (IR 5): "Without prejudice to the provisions of Articles (9) and (16) of the Law, the Data Subject shall have the…"
    # ("LAW", 10): [("IR", 15)],       # explicit (IR 15): "Except for what is stated in Paragraph (3) of Article (10) of the Law, when Processing Personal Data…" (+2 more)
    # ("LAW", 10): [("IR", 18)],       # explicit (IR 18): "…one for which it was initially collected as provided in Article 10 of the Law, it shall do the following:" (+2 more)
    # ("LAW", 15): [("IR", 20)],       # explicit (IR 20): "…from publicly available sources under paragraph (2) of Article 15 of the Law is allowed under the condition…" (+2 more)
    # ("LAW", 15): [("TRANSFER", 5)],  # explicit (TRANSFER 5): "Without prejudice to the provisions of Articles (8) and (15) of the Law and Article (17) of the…"
    # ("LAW", 16): [("IR", 5)],        # explicit (IR 5): "Without prejudice to the provisions of Articles (9) and (16) of the Law, the Data Subject shall have the…"
    # ("LAW", 17): [("IR", 22)],       # explicit (IR 22): "…of Personal Data referred to in paragraph (2) of Article 17 of the Law include correcting data that is…"
    # ("LAW", 18): [("IR", 8)],        # explicit (IR 8): "…article shall not prejudice the requirements specified in Article 18 of the Law and the legal requirements…"
    # ("LAW", 29): [("TRANSFER", 2)],  # explicit (TRANSFER 2): "…shall comply with subparagraph (d) of paragraph (1) of Article (29) of the Law, including:"
    # ("LAW", 29): [("TRANSFER", 4)],  # explicit (TRANSFER 4): "…stipulated in paragraphs (b) and (c) of paragraph (2) of Article (29) of the Law, or either of them."
    # ("LAW", 29): [("TRANSFER", 7)],  # explicit (TRANSFER 7): "…cases not exempted by subparagraph (c) of paragraph (2) of Article (29) of the Law."
    # ("LAW", 33): [("IR", 35)],       # explicit (IR 35): "…and Processors in accordance with paragraph (2) of Article 33 of the Law."
    # ("LAW", 33): [("IR", 36)],       # explicit (IR 36): "…Processing activities in accordance with paragraph (3) of Article 33 of the Law."
    # ("LAW", 41): [("IR", 21)],       # explicit (IR 21): "…ensure its agents commit to comply with the provisions of Article 41 of the Law."
    # ("IR", 17): [("TRANSFER", 5)],   # explicit (TRANSFER 5): "…to the provisions of Articles (8) and (15) of the Law and Article (17) of the Implementing Regulations, the Law…"

    # --- Candidates inside one document (explicit references) ---
    # ("LAW", 4): [("LAW", 9)],        # explicit (LAW 4): "…Regulations, and without prejudice to the provisions of Article (9) of this Law." (+1 more)
    # ("LAW", 4): [("LAW", 13)],       # explicit (LAW 13): "The rights of the Data Subject pursuant to Article (4) herein."
    # ("LAW", 4): [("LAW", 18)],       # explicit (LAW 4): "…by Data Subject, without prejudice to the provisions of Article (18) of this Law."
    # ("LAW", 5): [("LAW", 6)],        # explicit (LAW 6): "…be subject to the consent referred to in Paragraph (1) of Article (5) herein:"
    # ("LAW", 5): [("LAW", 7)],        # explicit (LAW 7): "The consent referred to in paragraph (1) of Article (5) of this Law may not form a condition of…"
    # ("LAW", 9): [("LAW", 16)],       # explicit (LAW 9): "…situations stated in Paragraphs (1, 2, 3, 4, 5) and (6) of Article (16) herein."
    # ("LAW", 10): [("LAW", 13)],      # explicit (LAW 13): "…Collection purpose or in cases other than those stated in Article (10) of this Law."
    # ("LAW", 18): [("LAW", 31)],      # explicit (LAW 31): "Without prejudice to Article (18) herein, the Controller shall maintain…"
    # ("LAW", 35): [("LAW", 36)],      # explicit (LAW 36): "In cases that are not covered in Article (35) herein and without prejudice to any harsher…"
    # ("LAW", 35): [("LAW", 39)],      # explicit (LAW 39): "Without prejudice to the provisions of Article (35) and Paragraph (1) of Article (36) of this…"
    # ("LAW", 36): [("LAW", 39)],      # explicit (LAW 39): "…to the provisions of Article (35) and Paragraph (1) of Article (36) of this Law, the Public Entity shall…"
    # ("IR", 4): [("IR", 12)],         # explicit (IR 12): "…of this through any available mean in accordance with Article (4) of this Regulation."
    # ("IR", 9): [("IR", 15)],         # explicit (IR 15): "…the Law, the Controller shall consider the provisions of Article (9) of this Regulation regarding Anonymisation."
    # ("IR", 9): [("IR", 25)],         # explicit (IR 9): "…in the circumstances specified in Paragraph (1) of Article 25 of this Regulation."
    # ("IR", 11): [("IR", 13)],        # explicit (IR 13): "In addition to what is stipulated in paragraph (1) of Article 11 of this Regulations, in case of Processing…"
    # ("IR", 11): [("IR", 29)],        # explicit (IR 29): "…from the Data Subject in accordance with the provisions of Article (11) of this Regulation."
    # ("IR", 16): [("IR", 20)],        # explicit (IR 20): "…the Controller shall comply with the provisions of Article 16 of this Regulation."
    # ("IR", 16): [("IR", 25)],        # explicit (IR 16): "…in accordance with the provisions of paragraph (2) of Article (25) of this Regulation."
    # ("IR", 32): [("IR", 33)],        # explicit (IR 33): "…Data Protection Officer, where required in accordance with Article (32) of this Regulation."
}

# Explicit references that were reviewed and deliberately left out of CROSS_REFS.
# Listing a pair here records that decision and stops the import warning about it;
# references nobody has reviewed yet (for example from a new document) still warn.
NOT_LINKED: list[tuple[tuple[str, int], tuple[str, int]]] = [
    # Between documents: only "without prejudice to Article X", which does not change the answer.
    (("LAW", 8), ("TRANSFER", 5)),     # TRANSFER 5: "Without prejudice to the provisions of Articles (8) and (15) of the Law and Article (17) of the…"
    (("LAW", 15), ("TRANSFER", 5)),    # TRANSFER 5: "Without prejudice to the provisions of Articles (8) and (15) of the Law and Article (17) of the…"
    (("LAW", 16), ("IR", 5)),          # IR 5: "Without prejudice to the provisions of Articles (9) and (16) of the Law, the Data Subject shall have the…"
    (("IR", 17), ("TRANSFER", 5)),     # TRANSFER 5: "…to the provisions of Articles (8) and (15) of the Law and Article (17) of the Implementing Regulations, the Law…"
    # Between documents: a passing mention, or already covered by a stronger link (LAW 5 <-> IR 11).
    (("LAW", 7), ("IR", 11)),          # IR 11: "…and obtaining consent shall comply with the provisions of Article (7) of the Law."
    (("LAW", 41), ("IR", 21)),         # IR 21: "…ensure its agents commit to comply with the provisions of Article 41 of the Law."
    # Inside one document: search finds these, and most are "without prejudice to Article X".
    (("LAW", 4), ("LAW", 9)),          # LAW 4: "…Regulations, and without prejudice to the provisions of Article (9) of this Law."
    (("LAW", 4), ("LAW", 13)),         # LAW 13: "The rights of the Data Subject pursuant to Article (4) herein."
    (("LAW", 4), ("LAW", 18)),         # LAW 4: "…by Data Subject, without prejudice to the provisions of Article (18) of this Law."
    (("LAW", 5), ("LAW", 6)),          # LAW 6: "…be subject to the consent referred to in Paragraph (1) of Article (5) herein:"
    (("LAW", 5), ("LAW", 7)),          # LAW 7: "The consent referred to in paragraph (1) of Article (5) of this Law may not form a condition of…"
    (("LAW", 9), ("LAW", 16)),         # LAW 9: "…situations stated in Paragraphs (1, 2, 3, 4, 5) and (6) of Article (16) herein."
    (("LAW", 10), ("LAW", 13)),        # LAW 13: "…Collection purpose or in cases other than those stated in Article (10) of this Law."
    (("LAW", 18), ("LAW", 31)),        # LAW 31: "Without prejudice to Article (18) herein, the Controller shall maintain…"
    (("LAW", 35), ("LAW", 39)),        # LAW 39: "Without prejudice to the provisions of Article (35) and Paragraph (1) of Article (36) of this…"
    (("LAW", 36), ("LAW", 39)),        # LAW 39: "…to the provisions of Article (35) and Paragraph (1) of Article (36) of this Law, the Public Entity shall…"
    (("IR", 4), ("IR", 12)),           # IR 12: "…of this through any available mean in accordance with Article (4) of this Regulation."
    (("IR", 9), ("IR", 15)),           # IR 15: "…the Law, the Controller shall consider the provisions of Article (9) of this Regulation regarding Anonymisation."
    (("IR", 9), ("IR", 25)),           # IR 9: "…in the circumstances specified in Paragraph (1) of Article 25 of this Regulation."
    (("IR", 11), ("IR", 13)),          # IR 13: "In addition to what is stipulated in paragraph (1) of Article 11 of this Regulations, in case of Processing…"
    (("IR", 11), ("IR", 29)),          # IR 29: "…from the Data Subject in accordance with the provisions of Article (11) of this Regulation."
    (("IR", 16), ("IR", 20)),          # IR 20: "…the Controller shall comply with the provisions of Article 16 of this Regulation."
    (("IR", 16), ("IR", 25)),          # IR 16: "…in accordance with the provisions of paragraph (2) of Article (25) of this Regulation."
    (("IR", 32), ("IR", 33)),          # IR 33: "…Data Protection Officer, where required in accordance with Article (32) of this Regulation."
]

# The map is expected to hold roughly this many pairs; outside the range is only a warning.
MIN_PAIRS, MAX_PAIRS = 10, 40

Article = tuple[str, int]


class CrossRefError(ValueError):
    """CROSS_REFS has a mistake. The message lists every problem found."""


def _ordered(a: Article, b: Article) -> tuple[Article, Article]:
    order = doc_order()
    return tuple(sorted((a, b), key=lambda k: (order.get(k[0], len(order)), k[1])))  # type: ignore[return-value]


def _pairs(cross_refs: dict) -> list[tuple[Article, Article]]:
    return [(key, target) for key, targets in cross_refs.items() for target in targets]


def _build_index(cross_refs: dict) -> dict[Article, list[Article]]:
    """Every article's partners in both directions: ("TRANSFER", 7) also points back to ("LAW", 29)."""
    index: dict[Article, list[Article]] = defaultdict(list)
    for key, target in _pairs(cross_refs):
        index[key].append(target)
        index[target].append(key)
    return index


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------

def get_related(doc: str, article: int, cross_refs: dict | None = None) -> list[Article]:
    """Articles linked to (doc, article) in either direction, ordered LAW -> IR -> TRANSFER.

    One hop only: partners of partners are not followed. cross_refs is for tests;
    by default the approved CROSS_REFS is used.

    Raises ValueError for a document code not in data/chunks.jsonl, such as "Law"
    instead of "LAW", so a caller's mistake isn't mistaken for "no partners".
    """
    order = doc_order()
    if doc not in order:
        raise ValueError(f"unknown document {doc!r}; use one of {', '.join(order)}")
    index = _INDEX if cross_refs is None else _build_index(cross_refs)
    key = (doc, int(article))
    return sorted({p for p in index.get(key, ()) if p != key}, key=lambda p: (order.get(p[0], len(order)), p[1]))


def get_related_with_text(doc: str, article: int, cross_refs: dict | None = None) -> list[dict]:
    """The partners from get_related with all of their paragraphs and their text.

    "source": "cross_ref" says the partner came from this map, not from search, so it has no
    relevance score.

    The text travels with the citation: a citation whose words have to be looked up is one a
    reader cannot read.
    """
    articles = articles_by_key()
    related = []
    for partner_doc, partner_article in get_related(doc, article, cross_refs):
        chunks = articles[(partner_doc, partner_article)]
        related.append({
            "doc": partner_doc,
            "article": partner_article,
            "display": display_name(partner_doc, partner_article),
            "title": chunks[0]["title"],
            "paragraphs": [{"paragraph": c["paragraph"], "text": c["text"]} for c in chunks],
            "source": "cross_ref",
        })
    return related


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def duplicate_keys(source: str) -> list[Article]:
    """Keys written more than once in the CROSS_REFS literal. Python keeps only the last one silently."""
    for node in ast.parse(source).body:
        target = node.target if isinstance(node, ast.AnnAssign) else (
            node.targets[0] if isinstance(node, ast.Assign) else None)
        if isinstance(target, ast.Name) and target.id == "CROSS_REFS" and isinstance(node.value, ast.Dict):
            keys = []
            for key_node in node.value.keys:
                try:
                    keys.append(ast.literal_eval(key_node))
                except (ValueError, TypeError, SyntaxError):
                    continue
            return sorted({k for k in keys if keys.count(k) > 1})
    return []


def missing_explicit_references(cross_refs: dict | None = None, not_linked: list | None = None) -> list[Reference]:
    """Explicit references whose article pair is in neither CROSS_REFS nor NOT_LINKED, one per pair."""
    cross_refs = CROSS_REFS if cross_refs is None else cross_refs
    not_linked = NOT_LINKED if not_linked is None else not_linked
    reviewed = {frozenset(pair) for pair in _pairs(cross_refs)} | {frozenset(pair) for pair in not_linked}
    missing: dict[frozenset, Reference] = {}
    for ref in find_references(load_chunks()):
        pair = frozenset({(ref.source_doc, ref.source_article), (ref.target_doc, ref.target_article)})
        if ref.method == "explicit" and pair not in reviewed:
            missing.setdefault(pair, ref)
    return list(missing.values())


def validate_cross_refs(cross_refs: dict | None = None, not_linked: list | None = None) -> list[str]:
    """Check the map and NOT_LINKED. Raise CrossRefError listing every mistake; return warnings.

    Mistakes: a document code other than those in data/chunks.jsonl (LAW, IR,
    TRANSFER), an article that doesn't exist, Article 1 (the glossary), a
    self-link, a duplicate target, the same pair listed twice, a key written
    twice, a pair both linked and in NOT_LINKED.
    Warnings: fewer than MIN_PAIRS or more than MAX_PAIRS pairs, and explicit
    references in the text that are neither linked nor in NOT_LINKED.
    """
    checking_module_map = cross_refs is None
    cross_refs = CROSS_REFS if checking_module_map else cross_refs
    not_linked = NOT_LINKED if not_linked is None else not_linked
    existing, docs = articles_by_key(), doc_order()
    errors: list[str] = []

    def valid_article(item, role: str) -> bool:
        if not (isinstance(item, tuple) and len(item) == 2
                and isinstance(item[0], str) and isinstance(item[1], int) and not isinstance(item[1], bool)):
            errors.append(f"{role} {item!r} must be a (doc, article) tuple such as ('LAW', 29)")
        elif item[0] not in docs:
            errors.append(f"{role} {item!r}: unknown document {item[0]!r}; use {', '.join(docs)}")
        elif item[1] == GLOSSARY_ARTICLE:
            errors.append(f"{role} {item!r}: Article {GLOSSARY_ARTICLE} is the glossary and is never linked")
        elif item not in existing:
            errors.append(f"{role} {item!r}: no such article in {CHUNKS_PATH.name}")
        else:
            return True
        return False

    listed_under: dict[frozenset, Article] = {}
    for key, targets in cross_refs.items():
        valid_article(key, "key")
        if not isinstance(targets, list):
            errors.append(f"targets of {key!r} must be a list such as [('IR', 33)]")
            continue
        valid_targets = [t for t in targets if valid_article(t, f"target of {key!r}")]
        for target, count in Counter(valid_targets).items():
            if count > 1:
                errors.append(f"{key!r} lists {target!r} {count} times")
            if target == key:
                errors.append(f"{key!r} is linked to itself")
                continue
            pair = frozenset({key, target})
            if pair in listed_under:
                errors.append(f"{key!r} <-> {target!r} is listed twice (under {listed_under[pair]!r} and {key!r});"
                              " keep one, lookups already work in both directions")
            listed_under.setdefault(pair, key)
    if checking_module_map:
        for key in duplicate_keys(Path(__file__).read_text(encoding="utf-8")):
            errors.append(f"key {key!r} is written more than once; Python keeps only the last,"
                          " so merge the targets into one list")

    rejected: set[frozenset] = set()
    for item in not_linked:
        if not (isinstance(item, tuple) and len(item) == 2 and all(isinstance(a, tuple) for a in item)):
            errors.append(f"NOT_LINKED entry {item!r} must be a pair such as (('LAW', 8), ('TRANSFER', 5))")
            continue
        if not all([valid_article(article, "NOT_LINKED entry") for article in item]):
            continue
        pair = frozenset(item)
        if len(pair) == 1:
            errors.append(f"NOT_LINKED entry {item!r} pairs an article with itself")
        elif pair in rejected:
            errors.append(f"NOT_LINKED lists {item!r} twice")
        elif pair in listed_under:
            errors.append(f"{item[0]!r} <-> {item[1]!r} is in both CROSS_REFS and NOT_LINKED; keep one")
        rejected.add(pair)
    if errors:
        raise CrossRefError("fix CROSS_REFS or NOT_LINKED in rag/cross_refs.py:\n  " + "\n  ".join(errors))

    found: list[str] = []
    pair_count = len({frozenset(pair) for pair in _pairs(cross_refs)})
    if not MIN_PAIRS <= pair_count <= MAX_PAIRS:
        found.append(f"CROSS_REFS has {pair_count} pairs; {MIN_PAIRS}-{MAX_PAIRS} expected")
    missing = missing_explicit_references(cross_refs, not_linked)
    if missing:
        between = sum(1 for ref in missing if ref.source_doc != ref.target_doc)
        found.append(f"{len(missing)} explicitly referenced article pairs are in neither CROSS_REFS nor NOT_LINKED"
                     f" ({between} between documents, {len(missing) - between} inside one);"
                     " run `python -m rag.cross_refs` to list them")
    return found


def print_report(cross_refs: dict | None = None) -> None:
    """Print the approved map as a table, then the explicit references it doesn't include."""
    cross_refs = CROSS_REFS if cross_refs is None else cross_refs
    order = doc_order()
    pairs = sorted({_ordered(a, b) for a, b in _pairs(cross_refs)},
                   key=lambda p: [(order.get(k[0], len(order)), k[1]) for k in p])
    print(f"Approved cross-references ({len(pairs)} pairs):")
    if not pairs:
        print("  none yet: uncomment the pairs you approve in rag/cross_refs.py")
    for a, b in pairs:
        print(f"  {display_name(*a)} ↔ {display_name(*b)}")

    print(f"\nReviewed and left out (NOT_LINKED): {len(NOT_LINKED)} pairs")
    missing = sorted(missing_explicit_references(cross_refs),
                     key=lambda r: (r.source_doc == r.target_doc, order[r.source_doc], r.source_article))
    print(f"\nExplicit references not reviewed yet ({len(missing)}):")
    if not missing:
        print("  none: every explicit reference is in CROSS_REFS or NOT_LINKED")
    for ref in missing:
        where = "between documents" if ref.source_doc != ref.target_doc else "inside one document"
        print(f"  {ref.source_doc} {ref.source_article} -> {ref.target_doc} {ref.target_article}"
              f" ({where}): {ref.excerpt}")


for _warning in validate_cross_refs():
    warnings.warn(_warning)
_INDEX = _build_index(CROSS_REFS)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print_report()
