"""Suggest cross-reference candidates for rag/cross_refs.py.

The map in rag/cross_refs.py is written by hand. This script only helps find
candidates and never edits the map. It writes data/cross_ref_candidates.csv:

    explicit     the text names the article: "Article (29) of the Law"
    ambiguous    an article number whose document isn't stated for sure
                 ("Article (4) of the Regulation", or no document named)
    title_match  articles in different documents about the same subject: similar
                 titles or strong keyword overlap. Weaker; check them yourself.

Article 1 (the glossary) and self-references are skipped. Values typed in the
"approve" column are kept when the file is regenerated.

Usage:
    python scripts/suggest_cross_refs.py              # write the CSV and print a summary
    python scripts/suggest_cross_refs.py --map-lines  # also print commented-out map lines
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag.corpus import articles_by_key, display_name, doc_order, load_chunks  # noqa: E402
from rag.glossary import GLOSSARY_ARTICLE  # noqa: E402
from rag.references import Reference, find_references  # noqa: E402

CANDIDATES_PATH = ROOT / "data" / "cross_ref_candidates.csv"
COLUMNS = ["source_doc", "source_article", "target_doc", "target_article", "method", "evidence", "approve"]

# title_match: a pair needs at least MIN_SHARED_KEYWORDS shared keywords, and a
# score of STRONG_SCORE, or MIN_SCORE when one article is the other's best match.
MIN_SCORE = 0.15
STRONG_SCORE = 0.25
MIN_SHARED_KEYWORDS = 2

# Common English words, plus words found in almost every article of these texts.
STOPWORDS = frozenset("""
    about above after against all also and any are article articles authority based been before being below
    between both can case cases competent controller controllers does during each either ensure entities entity
    following for from further had has have implementing include includes including into its kingdom law laws
    least less may measures more most must necessary one only order other over paragraph paragraphs per personal
    prejudice provided provision provisions purpose purposes regulation regulations related relevant same set
    shall should specified stated stipulated subject subjects such take taken than that the their them there these
    they this those through two under until upon very when where which while who whom whose will with within
    without would data processor out apply applies applicable accordance not what except whether according cause
""".split())


def pair_key(a: tuple[str, int], b: tuple[str, int]) -> tuple[tuple[str, int], tuple[str, int]]:
    """The two articles in LAW -> IR -> TRANSFER order, then by article number."""
    order = doc_order()
    return tuple(sorted((a, b), key=lambda k: (order[k[0]], k[1])))  # type: ignore[return-value]


# --------------------------------------------------------------------------
# Explicit and ambiguous references
# --------------------------------------------------------------------------

def reference_rows(references: list[Reference]) -> list[dict]:
    """One row per referenced article, with every sentence that mentions it."""
    grouped: dict[tuple, list[str]] = defaultdict(list)
    for ref in references:
        key = (ref.source_doc, ref.source_article, ref.target_doc or "", ref.target_article, ref.method)
        if ref.sentence not in grouped[key]:
            grouped[key].append(ref.sentence)
    return [dict(zip(COLUMNS, [*key, " | ".join(sentences), ""])) for key, sentences in grouped.items()]


# --------------------------------------------------------------------------
# Implicit partners (title_match)
# --------------------------------------------------------------------------

def _stem(word: str) -> str:
    for suffix in ("ions", "ing", "ion", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def title_match_rows(explicit_pairs: set) -> list[dict]:
    """Pairs of articles in different documents with similar titles or overlapping keywords (TF-IDF cosine)."""
    articles = {key: chunks for key, chunks in articles_by_key().items() if key[1] != GLOSSARY_ARTICLE}
    counts: dict[tuple[str, int], Counter] = {}
    surface: dict[str, Counter] = defaultdict(Counter)  # stem -> words it came from, for readable evidence
    for key, chunks in articles.items():
        words = re.findall(r"[a-z]+", (chunks[0]["title"] + " " + " ".join(c["text"] for c in chunks)).lower())
        stems = []
        for word in words:
            if len(word) >= 3 and word not in STOPWORDS:
                stems.append(_stem(word))
                surface[stems[-1]][word] += 1
        counts[key] = Counter(stems)
    document_frequency = Counter(stem for c in counts.values() for stem in c)
    total = len(counts)
    vectors = {key: {s: (1 + math.log(n)) * math.log(total / document_frequency[s]) for s, n in c.items()}
               for key, c in counts.items()}
    norms = {key: math.sqrt(sum(w * w for w in v.values())) or 1.0 for key, v in vectors.items()}

    def score(a, b) -> float:
        return sum(w * vectors[b][s] for s, w in vectors[a].items() if s in vectors[b]) / (norms[a] * norms[b])

    def shared_keywords(a, b) -> list[str]:
        weights = sorted(((vectors[a][s] * vectors[b][s], s) for s in vectors[a] if s in vectors[b]), reverse=True)
        return [surface[s].most_common(1)[0][0] for w, s in weights if w > 0][:6]

    docs = list(doc_order())
    best: dict[tuple, tuple[str, int]] = {}  # (article, other doc) -> best match there
    scores: dict[tuple, float] = {}
    for a in vectors:
        for doc in docs:
            if doc == a[0]:
                continue
            for b in (k for k in vectors if k[0] == doc):
                scores[pair_key(a, b)] = scores.get(pair_key(a, b)) or score(a, b)
            best[(a, doc)] = max((k for k in vectors if k[0] == doc), key=lambda b: scores[pair_key(a, b)])

    rows = []
    for (a, b), value in sorted(scores.items(), key=lambda item: -item[1]):
        keywords = shared_keywords(a, b)
        best_match = best[(a, b[0])] == b or best[(b, a[0])] == a
        if (a, b) in explicit_pairs or len(keywords) < MIN_SHARED_KEYWORDS:
            continue
        if not (value >= STRONG_SCORE or (value >= MIN_SCORE and best_match)):
            continue
        titles = " / ".join(f'{doc} {n}: "{articles[(doc, n)][0]["title"] or "(no title)"}"' for doc, n in (a, b))
        evidence = f"{titles}; shared keywords: {', '.join(keywords)}; score {value:.2f}"
        rows.append(dict(zip(COLUMNS, [a[0], a[1], b[0], b[1], "title_match", evidence, ""])))
    return rows


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def load_approvals(path: Path) -> dict[tuple, str]:
    """Values already typed in the approve column, so a rerun doesn't lose them."""
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {tuple(row[c] for c in COLUMNS[:5]): row["approve"] for row in csv.DictReader(fh) if row.get("approve")}


def write_candidates(path: Path, rows: list[dict]) -> int:
    approvals = load_approvals(path)
    kept = 0
    for row in rows:
        row["approve"] = approvals.get(tuple(str(row[c]) for c in COLUMNS[:5]), "")
        kept += bool(row["approve"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:  # BOM so Excel reads UTF-8
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return kept


def map_lines(references: list[Reference]) -> list[str]:
    """Commented-out CROSS_REFS lines for every explicit candidate, other-document pairs first."""
    evidence: dict[tuple, list[Reference]] = defaultdict(list)
    for ref in references:
        if ref.method == "explicit":
            evidence[pair_key((ref.source_doc, ref.source_article), (ref.target_doc, ref.target_article))].append(ref)
    order = doc_order()
    lines = {True: [], False: []}
    for (a, b), refs in sorted(evidence.items(), key=lambda item: [(order[k[0]], k[1]) for k in item[0]]):
        first = refs[0]
        more = f" (+{len(refs) - 1} more)" if len(refs) > 1 else ""
        entry = f'# ("{a[0]}", {a[1]}): [("{b[0]}", {b[1]})],'
        lines[a[0] != b[0]].append(
            f'    {entry:<34} # explicit ({first.source_doc} {first.source_article}): "{first.excerpt}"{more}')
    return (["    # --- Candidates between documents (explicit references) ---"] + lines[True]
            + ["", "    # --- Candidates inside one document (explicit references) ---"] + lines[False])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=CANDIDATES_PATH, help="candidates CSV")
    parser.add_argument("--map-lines", action="store_true", help="print commented-out lines for rag/cross_refs.py")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    references = find_references(load_chunks())
    rows = reference_rows(references)
    explicit_pairs = {pair_key((r.source_doc, r.source_article), (r.target_doc, r.target_article))
                      for r in references if r.method == "explicit"}
    rows += title_match_rows(explicit_pairs)
    kept = write_candidates(args.out, rows)

    counts = Counter(row["method"] for row in rows)
    between = sum(1 for a, b in explicit_pairs if a[0] != b[0])
    print(f"Candidates written to {args.out}:")
    print(f"  explicit     {counts['explicit']:>3} rows  ({len(explicit_pairs)} article pairs:"
          f" {between} between documents, {len(explicit_pairs) - between} inside one document)")
    print(f"  ambiguous    {counts['ambiguous']:>3} rows")
    print(f"  title_match  {counts['title_match']:>3} rows")
    print(f"  approve values kept from the previous file: {kept}")
    missing = sorted({(r.target_doc, r.target_article) for r in references
                      if r.target_doc and (r.target_doc, r.target_article) not in articles_by_key()})
    if missing:
        print(f"  WARNING references to articles that don't exist: {missing}")

    try:
        from rag import cross_refs
    except Exception as exc:  # the map is invalid: show why instead of a traceback
        print(f"\nApproved map: ERROR {exc}")
        return 1
    print()
    cross_refs.print_report()

    if args.map_lines:
        print("\nCommented-out lines for CROSS_REFS in rag/cross_refs.py:\n")
        print("\n".join(map_lines(references)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
