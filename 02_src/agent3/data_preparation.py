"""Data preparation step of the PDPL RAG pipeline.

Extracts the three source PDFs page by page, cleans the text, splits each
document by article and each article by its numbered paragraphs ("1-", "1."),
never by length. Output is data/chunks.jsonl, one JSON object per paragraph:

    {"id": "IR_26_6", "doc": "IR", "article": 26, "paragraph": 6, "title": "Processing Health Data",
     "kind": "obligation", "text": "Health Data Processing should be limited to the minimum..."}

- id is DOC_ARTICLE_PARAGRAPH. It depends only on the document structure, so it
  is the same on every run; text outside a numbered paragraph uses 0 ("IR_26_0").
  Ids must be unique, otherwise nothing is written.
- doc is always LAW, IR or TRANSFER.
- paragraph is null for text that is not a numbered paragraph: the lead-in
  sentence before paragraph 1, or an article with no numbered paragraphs.
- A lead-in ending in ":" whose items all have MAX_LIST_ITEM_WORDS (25) words or
  fewer is one chunk with the items inside, numbers kept ("IR_10_0" holds
  "1- E-mail.", "2- Text messages.", ...), since such items mean nothing alone.
- Lettered items ("a)", "A.") stay inside the numbered paragraph they belong to.
- kind is one of:
    obligation  a duty, prohibition, permission or right binding a Controller,
                Processor or other regulated party
    definition  defines a term or what does or does not count as something
    procedural  how the texts operate: scope, exceptions to a provision,
                delegation to the Regulations, entry into force, complaints, appeals
    authority   powers and duties of the Competent Authority, courts, committees
                and the Public Prosecution, including penalties
  kind is drafted by keyword rules. Every run also writes data/kind_review.csv
  (id, rule_kind, reviewed_kind, text); a kind typed into reviewed_kind replaces
  the rule's kind on this and later runs.

Article 1 of every document is a glossary and never becomes a chunk (see
rag/glossary.py). Its "Term: definition" items are written word for word to
data/glossary.json, with aliases from data/glossary_aliases.json merged in, and
to data/glossary_review.csv for checking against the PDFs.

Usage:
    python data_preparation.py [--kb-dir knowledge_base] [--out data/chunks.jsonl]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

try:
    import pymupdf
except ImportError:  # PyMuPDF < 1.24 only ships the legacy module name
    import fitz as pymupdf

from rag.glossary import GLOSSARY_ARTICLE, assert_no_glossary_chunks, normalize_term

ROOT = Path(__file__).resolve().parent

# Document codes must stay identical across every stage of the pipeline.
# To add a document, put its PDF in knowledge_base/ and give it a new code here.
DOCUMENTS = {
    "LAW": "PDPL.pdf",
    "IR": "ImplementingRegulationPersonalDataProtectionLaw.pdf",
    "TRANSFER": "RegulationonPersonalDataEN.pdf",
}

# Share of the page height at the top and bottom treated as header/footer area.
MARGIN_RATIO = 0.12
# A margin line repeated on at least this share of pages is a header or footer.
REPEAT_RATIO = 0.5
# Lines whose vertical centres are this close (pt) form one visual line.
SAME_LINE_TOLERANCE = 3.0
# Headings are set at least this much (pt) larger than the body text.
HEADING_SIZE_DELTA = 1.0
# A lead-in's list stays one chunk when every item has at most this many words:
# items like "E-mail." (IR Article 10) can't be found or understood on their own.
MAX_LIST_ITEM_WORDS = 25

# --------------------------------------------------------------------------
# Regular expressions
# --------------------------------------------------------------------------

_UNITS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_UNIT_ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TEEN_ORDINALS = ["tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth",
                  "seventeenth", "eighteenth", "nineteenth"]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_TEN_ORDINALS = ["twentieth", "thirtieth", "fortieth", "fiftieth", "sixtieth", "seventieth", "eightieth", "ninetieth"]

WORD_VALUES: dict[str, int] = {}
for _i, (_c, _o) in enumerate(zip(_UNITS, _UNIT_ORDINALS), start=1):
    WORD_VALUES[_c] = WORD_VALUES[_o] = _i
for _i, (_c, _o) in enumerate(zip(_TEENS, _TEEN_ORDINALS), start=10):
    WORD_VALUES[_c] = WORD_VALUES[_o] = _i
for _i, (_c, _o) in enumerate(zip(_TENS, _TEN_ORDINALS), start=2):
    WORD_VALUES[_c] = WORD_VALUES[_o] = _i * 10

# Longest alternatives first so "seventeen" is not read as "seven".
_word_alt = "|".join(sorted(WORD_VALUES, key=len, reverse=True))
_tens_alt = "|".join(_TENS)
_unit_alt = "|".join(sorted(_UNITS + _UNIT_ORDINALS, key=len, reverse=True))
WORD_NUMBER = rf"(?:(?:{_tens_alt})[\s-]+(?:{_unit_alt})|{_word_alt})"

# A heading occupies its own line: "Article 6", "Article (6)", "Article Six",
# optionally followed by a separator and the title ("Article 6: Consent").
# Cross-references such as "Article (29) of the Law" have no separator after
# the number and are therefore never matched.
HEADING_RE = re.compile(
    rf"^Article\s*(?P<num>\(\s*\d{{1,3}}\s*\)|\d{{1,3}}|{WORD_NUMBER})"
    rf"(?:\s*[:\-–—.]\s*(?P<title>.*))?\s*$",
    re.IGNORECASE,
)

# Paragraph markers at the start of a line: "1-", "1.", "1)", "a)", "A.".
# Parenthesised forms like "(b)" are left out on purpose: they occur inside
# sentences ("subparagraph (d) of paragraph (1)") and can start a wrapped line.
MARKER_RE = re.compile(r"^(?:\d{1,2}\s*-\s*(?=[A-Z(])|\d{1,2}[.)](?=\s|$)|[a-z]\)(?=\s|$)|[A-Z][.)](?=\s|$))")
BARE_MARKER_RE = re.compile(r"^(?:\d{1,2}\s*[-.)]|[a-zA-Z][.)])$")
# Top-level numbered paragraph at the start of a built paragraph.
PARAGRAPH_NUMBER_RE = re.compile(r"^(\d{1,2})\s*[-.)]\s*")
PAGE_NUMBER_RE = re.compile(r"^(?:page\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?$", re.IGNORECASE)

QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'",
                        "“": '"', "”": '"', "„": '"', "«": '"', "»": '"'})


# --------------------------------------------------------------------------
# Data structures
# --------------------------------------------------------------------------

@dataclass
class Line:
    """One visual line of text with the layout data needed for cleaning."""

    page: int  # 1-based
    text: str
    size: float  # largest font size on the line
    bold: bool  # most characters are bold
    x0: float
    y0: float
    y1: float
    page_height: float
    gap_before: bool = False  # a blank line separates it from the previous line

    @property
    def in_margin(self) -> bool:
        return (self.y1 <= self.page_height * MARGIN_RATIO
                or self.y0 >= self.page_height * (1 - MARGIN_RATIO))


@dataclass
class Article:
    doc: str
    number: int
    title: str
    lines: list[Line] = field(default_factory=list)

    def to_records(self) -> list[dict]:
        """One record per numbered paragraph, each carrying the article number and title.

        A lead-in introducing only short items keeps them in one record, with the
        items' own numbers left in the text so they can still be cited.
        """
        paragraphs = build_paragraphs(self.lines)
        units = split_paragraph_units(paragraphs)
        is_definitions = bool(re.search(r"\bdefinitions?\b", self.title, re.I)) or any(
            DEFINITIONS_ARTICLE_RE.search(text) for number, text in units if number is None)
        if not is_definitions and is_short_list(units):
            units = [(None, "\n".join(paragraphs))]
        records, lead_in_kind = [], None
        for number, text in units:
            kind = "definition" if is_definitions else classify_paragraph(text.split("\n", 1)[0], lead_in_kind)
            if number is None:
                lead_in_kind = kind
            records.append({
                "id": f"{self.doc}_{self.number}_{number if number is not None else 0}",
                "doc": self.doc,
                "article": self.number,
                "paragraph": number,
                "title": self.title,
                "kind": kind,
                "text": text,
            })
        return records


# --------------------------------------------------------------------------
# 1. Extraction
# --------------------------------------------------------------------------

def clean_chars(text: str) -> str:
    """Normalise Unicode and drop control, format and private-use characters."""
    text = unicodedata.normalize("NFKC", text).translate(QUOTES).replace("\t", " ")
    text = "".join(ch for ch in text
                   if unicodedata.category(ch) not in {"Cc", "Cf", "Co", "Cs"} and ch != "�")
    return re.sub(r"\s+", " ", text).strip()


def extract_lines(pdf_path: Path) -> tuple[list[Line], int]:
    """Return the visual lines of every page, in reading order, with page numbers."""
    lines: list[Line] = []
    with pymupdf.open(pdf_path) as doc:
        for page_index, page in enumerate(doc):
            raw, seen = [], set()
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    spans = line["spans"]
                    if not spans:
                        continue
                    x0, y0, x1, y1 = line["bbox"]
                    # Some PDFs draw the same text twice at one spot (e.g. "PublicPublic").
                    fingerprint = ("".join(s["text"] for s in spans), round(x0), round(y0), round(x1), round(y1))
                    if fingerprint in seen:
                        continue
                    seen.add(fingerprint)
                    raw.append({"spans": spans, "x0": x0, "x1": x1, "y0": y0, "y1": y1, "ym": (y0 + y1) / 2})
            lines.extend(_merge_visual_lines(raw, page_index + 1, page.rect.height))
        return lines, doc.page_count


def _merge_visual_lines(raw: list[dict], page_no: int, page_height: float) -> list[Line]:
    """Join fragments sharing a baseline (e.g. a marker "1." and its text) into one line."""
    raw.sort(key=lambda r: (r["ym"], r["x0"]))
    groups: list[list[dict]] = []
    for item in raw:
        if groups and abs(item["ym"] - groups[-1][0]["ym"]) <= SAME_LINE_TOLERANCE:
            groups[-1].append(item)
        else:
            groups.append([item])

    merged = []
    for group in groups:
        group.sort(key=lambda r: r["x0"])
        text, prev_x1 = "", None
        sizes, bold_chars, chars = [], 0, 0
        for item in group:
            piece = "".join(span["text"] for span in item["spans"])
            if prev_x1 is not None and item["x0"] - prev_x1 > 1.0:
                text += " "
            text += piece
            prev_x1 = item["x1"]
            for span in item["spans"]:
                n = len(span["text"].strip())
                if not n:
                    continue
                sizes.append(span["size"])
                chars += n
                if span["flags"] & pymupdf.TEXT_FONT_BOLD or re.search(r"bold|-bo\b|black", span["font"], re.I):
                    bold_chars += n
        merged.append(Line(
            page=page_no,
            text=clean_chars(text),
            size=round(max(sizes), 1) if sizes else 0.0,
            bold=chars > 0 and bold_chars / chars >= 0.5,
            x0=group[0]["x0"],
            y0=min(r["y0"] for r in group),
            y1=max(r["y1"] for r in group),
            page_height=page_height,
        ))
    return merged


# --------------------------------------------------------------------------
# 2. Cleaning
# --------------------------------------------------------------------------

def _furniture_key(text: str) -> str:
    return re.sub(r"\d+", "#", text.lower())


def remove_page_furniture(lines: list[Line], page_count: int) -> list[Line]:
    """Drop repeated headers/footers, page numbers, decorative and blank lines.

    Blank lines are not kept, but they mark a paragraph gap on the next line.
    """
    pages_by_key: dict[str, set[int]] = defaultdict(set)
    for line in lines:
        if line.text and line.in_margin:
            pages_by_key[_furniture_key(line.text)].add(line.page)
    threshold = max(2, math.ceil(page_count * REPEAT_RATIO))
    repeated = {key for key, pages in pages_by_key.items() if len(pages) >= threshold}

    kept: list[Line] = []
    blank_pending = False
    for line in lines:
        if kept and kept[-1].page != line.page:
            blank_pending = False
        if not line.text:
            blank_pending = True
            continue
        if line.in_margin and (_furniture_key(line.text) in repeated or PAGE_NUMBER_RE.match(line.text)):
            continue
        if not any(ch.isalnum() for ch in line.text):  # "!", "* * *", stray punctuation
            continue
        line.gap_before = blank_pending and bool(kept) and kept[-1].page == line.page
        blank_pending = False
        kept.append(line)
    return kept


def build_paragraphs(lines: list[Line]) -> list[str]:
    """Rejoin wrapped lines into paragraphs; numbered items start a new paragraph."""
    paragraphs: list[str] = []
    for line in lines:
        text = line.text
        if not paragraphs:
            paragraphs.append(text)
        elif BARE_MARKER_RE.match(paragraphs[-1]):  # "1." on its own, text follows
            paragraphs[-1] += " " + text
        elif paragraphs[-1].count("(") > paragraphs[-1].count(")"):
            # Inside a wrapped reference: "Paragraphs (1, 2," + "5) and (6) of Article (15)"
            paragraphs[-1] += " " + text
        elif MARKER_RE.match(text) or (line.gap_before and paragraphs[-1].endswith((".", ":", ";"))):
            paragraphs.append(text)
        elif re.search(r"[A-Za-z]-$", paragraphs[-1]) and text[:1].isalpha():  # "sub-" + "paragraphs"
            paragraphs[-1] += text
        else:
            paragraphs[-1] += " " + text
    return [re.sub(r" {2,}", " ", p).strip() for p in paragraphs]


def split_paragraph_units(paragraphs: list[str]) -> list[tuple[int | None, str]]:
    """Group an article's paragraphs under their paragraph number, with the number removed.

    Lettered items and other unnumbered text join the numbered paragraph above
    them; text before paragraph 1 forms a lead-in unit numbered None.
    """
    units: list[tuple[int | None, list[str]]] = []
    for paragraph in paragraphs:
        match = PARAGRAPH_NUMBER_RE.match(paragraph)
        if match:
            units.append((int(match.group(1)), [paragraph[match.end():]]))
        elif units:
            units[-1][1].append(paragraph)
        else:
            units.append((None, [paragraph]))
    return [(number, "\n".join(parts)) for number, parts in units]


def is_short_list(units: list[tuple[int | None, str]]) -> bool:
    """True when a lead-in ending in ":" is followed only by items of MAX_LIST_ITEM_WORDS words or fewer."""
    if len(units) < 2:
        return False
    (lead_in_number, lead_in_text), items = units[0], units[1:]
    return (lead_in_number is None
            and lead_in_text.rstrip().endswith(":")
            and all(len(text.split()) <= MAX_LIST_ITEM_WORDS for _, text in items))


def numbers_in_text(text: str) -> list[int]:
    """Paragraph numbers written inside a record's text, as in a list kept as one chunk."""
    return [int(m.group(1)) for line in text.split("\n") if (m := PARAGRAPH_NUMBER_RE.match(line))]


# --------------------------------------------------------------------------
# 3. Splitting by article
# --------------------------------------------------------------------------

def parse_article_number(raw: str) -> int:
    raw = raw.strip("() \t").lower()
    if raw.isdigit():
        return int(raw)
    return sum(WORD_VALUES[word] for word in re.split(r"[\s-]+", raw) if word)


def body_font_size(lines: list[Line]) -> float:
    weights: Counter[float] = Counter()
    for line in lines:
        weights[line.size] += len(line.text)
    return weights.most_common(1)[0][0] if weights else 0.0


def split_articles(doc_code: str, lines: list[Line]) -> list[Article]:
    """Split a document at article headings; text before the first heading is dropped.

    Each article is kept whole however long it is, so its rules stay with its
    title and its paragraph numbering.
    """
    body_size = body_font_size(lines)

    def styled(line: Line) -> bool:
        return line.size >= body_size + HEADING_SIZE_DELTA or line.bold

    # If the document styles its headings, require that style so a wrapped
    # body line that happens to look like a heading is not taken as one.
    require_style = any(HEADING_RE.match(l.text) and styled(l) for l in lines)

    articles: list[Article] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        match = HEADING_RE.match(line.text)
        if match and (styled(line) or not require_style):
            title_parts = [match.group("title") or ""]
            i += 1
            # Long titles wrap onto following lines set in the same heading size.
            while (require_style and i < len(lines)
                   and lines[i].size >= body_size + HEADING_SIZE_DELTA
                   and abs(lines[i].size - line.size) < 1.0
                   and not HEADING_RE.match(lines[i].text)):
                title_parts.append(lines[i].text)
                i += 1
            title = " ".join(p for p in title_parts if p).strip(" :-.")
            articles.append(Article(doc_code, parse_article_number(match.group("num")), title))
            continue
        if articles:
            articles[-1].lines.append(line)
        i += 1
    return articles


# --------------------------------------------------------------------------
# 4. Paragraph kind
# --------------------------------------------------------------------------
# Rule-based: the words before the paragraph's main verb ("The Controller shall",
# "The Competent Authority may", "The Regulations shall set out") say who the
# rule is about, and a few fixed phrases mark definitions, scope and penalties.

KINDS = ("obligation", "definition", "procedural", "authority")

_MODALS = (r"shall|must|should|may|is required|are required|is responsible|is not permissible"
           r"|is allowed|is exempt|ha(?:s|ve) the (?:right|powers?)")
MAIN_VERB_RE = re.compile(
    rf"\b(?:{_MODALS}|applies|excludes|includes?|means that|refers to|is to|(?:do|does) not prejudice)\b", re.I)

AUTHORITY_ACTOR_RE = re.compile(
    r"\b(?:competent authority|competent court|public prosecution|committee"
    r"|employees and workers (?:appointed|referred))\b", re.I)
REGULATED_ACTOR_RE = re.compile(
    r"\b(?:controllers?|(?:sub-)?processors?|public entit(?:y|ies)|data subjects?|legal guardian"
    r"|data protection officer|individuals?|persons?|anyone|sender|entity)\b", re.I)
# The Law or Regulations as the subject of the whole clause ("the Regulations
# shall set out"), not inside a reference ("referred to in Article (5) of this Law").
INSTRUMENT_SUBJECT_RE = re.compile(
    r"(?:the |this )?(?:provisions (?:and procedures )?(?:of|stated in) (?:the|this) (?:law|regulations?|article)"
    r"(?: and its regulations)?|law(?: and regulations)?|regulations?|paragraph \(\d+\) of this article)", re.I)

DEFINITIONS_ARTICLE_RE = re.compile(r"shall have the meanings? assigned", re.I)
LIFECYCLE_RE = re.compile(r"\b(?:comes?|enters?) into force\b|\bofficial gazette\b|^repealed\b", re.I)
PENALTY_RE = re.compile(r"\b(?:punished|imprisonment|fine not exceeding|confiscation)\b", re.I)
REMEDY_RE = re.compile(
    r"\bmay submit (?:to the competent authority )?(?:a|any) complaint\b|\bright to appeal\b"
    r"|\bcomplaint shall include\b|\bmay apply to (?:a|the) competent court\b", re.I)
DEFINING_RE = re.compile(
    r"\bmeans that\b|\brefers to\b|\bshall (?:no longer |not )?be considered\b|^the purpose of [\w\s]+ is to\b", re.I)
SCOPE_RE = re.compile(
    r"\bapplies to\b|\bexcludes\b|\bshall (?:not |also )?apply\b|\b(?:do|does|shall) not prejudice\b", re.I)


def subject_actor(subject: str) -> str | None:
    """Classify the words before the main verb as "instrument", "authority", "regulated" or None."""
    clauses = [c.strip() for c in re.split(r"[,;]", subject) if c.strip()]
    if clauses and INSTRUMENT_SUBJECT_RE.fullmatch(clauses[-1]):
        return "instrument"
    # The actor named closest to the verb is the grammatical subject.
    last_authority = max((m.end() for m in AUTHORITY_ACTOR_RE.finditer(subject)), default=-1)
    last_regulated = max((m.end() for m in REGULATED_ACTOR_RE.finditer(subject)), default=-1)
    if last_authority == last_regulated == -1:
        return None
    return "authority" if last_authority > last_regulated else "regulated"


def classify_paragraph(lead: str, lead_in_kind: str | None = None) -> str:
    """Return the kind of a paragraph from its first line."""
    lead = re.sub(r"\bas the case may be\b", "", lead, flags=re.I)
    if LIFECYCLE_RE.search(lead):
        return "procedural"
    if PENALTY_RE.search(lead):
        return "authority"
    if REMEDY_RE.search(lead):
        return "procedural"

    verb = MAIN_VERB_RE.search(lead)
    if verb is None:
        # A bare list item ("E-mail.", "The right to be informed ...") takes the kind
        # of the lead-in sentence. Items listed under a delegation to the Regulations
        # are the controls being required, so they count as obligations.
        return lead_in_kind if lead_in_kind in ("obligation", "definition", "authority") else "obligation"

    actor = subject_actor(lead[:verb.start()])
    if actor == "authority":
        return "authority"
    if actor == "instrument":
        return "procedural"
    if actor is None:
        if DEFINING_RE.search(lead) or verb.group().lower() in {"include", "includes", "means that", "refers to"}:
            return "definition"
        if SCOPE_RE.search(lead):
            return "procedural"
    return "obligation"


# --------------------------------------------------------------------------
# 5. Manual kind review
# --------------------------------------------------------------------------

REVIEW_COLUMNS = ["id", "rule_kind", "reviewed_kind", "text"]


def _squash(text: str) -> str:
    """Whitespace-insensitive form, so line endings changed by Excel don't count as edits."""
    return " ".join(text.split())


def load_kind_review(path: Path) -> dict[str, dict]:
    """Read the review CSV into {id: row}; an absent file means nothing reviewed yet."""
    if not path.is_file():
        return {}
    raw = path.read_bytes()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:  # saved from Excel as plain "CSV" in the Windows code page
        content = raw.decode("cp1252")
    # Excel uses ";" instead of "," in regions where "," is the decimal separator.
    try:
        dialect = csv.Sniffer().sniff(content.split("\n", 1)[0], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(content, newline=""), dialect=dialect)
    missing = [c for c in REVIEW_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"{path} is missing columns {missing}")
    return {row["id"].strip(): row for row in reader if (row["id"] or "").strip()}


def apply_kind_review(records: list[dict], review: dict[str, dict]) -> tuple[dict[str, str], list[str], list[str]]:
    """Replace rule-drafted kinds with the reviewer's, returning (corrections kept, warnings, errors).

    A correction is dropped with a warning when its id no longer exists or its
    text changed since the review, so a manual label is never applied to text
    nobody checked. Unknown kinds are errors and nothing is applied.
    """
    by_id = {r["id"]: r for r in records}
    kept: dict[str, str] = {}
    warnings: list[str] = []
    errors: list[str] = []
    for chunk_id, row in review.items():
        value = (row["reviewed_kind"] or "").strip().lower()
        if not value:
            continue
        if value not in KINDS:
            errors.append(f"{chunk_id}: reviewed_kind {row['reviewed_kind']!r} is not one of {', '.join(KINDS)}")
        elif chunk_id not in by_id:
            warnings.append(f"{chunk_id}: no longer exists, correction {value!r} dropped")
        elif _squash(row["text"] or "") != _squash(by_id[chunk_id]["text"]):
            warnings.append(f"{chunk_id}: text changed since the review, correction {value!r} dropped; review it again")
        else:
            kept[chunk_id] = value
    if not errors:
        for chunk_id, value in kept.items():
            by_id[chunk_id]["kind"] = value
    return kept, warnings, errors


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig adds the byte-order mark Excel needs to open the file as UTF-8.
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def export_kind_review(path: Path, records: list[dict], rule_kinds: dict[str, str], kept: dict[str, str]) -> None:
    """Write every chunk in document order, carrying over the corrections still valid."""
    write_csv(path, REVIEW_COLUMNS,
              [[r["id"], rule_kinds[r["id"]], kept.get(r["id"], ""), r["text"]] for r in records])


# --------------------------------------------------------------------------
# 6. Glossary (Article 1)
# --------------------------------------------------------------------------
# Every item in Article 1 of LAW, IR and TRANSFER reads "Term: definition"
# ("1-Law: The Personal Data Protection Law.", "1. Regulation: ..."). Bold can't
# be used to find the term: TRANSFER's terms are not bold.

GLOSSARY_REVIEW_COLUMNS = ["term", "doc", "paragraph", "definition"]
DEFINITION_ITEM_RE = re.compile(r"^(?P<term>[^:\n]+?)\s*:\s*(?P<definition>.*)$", re.S)
# IR and TRANSFER open with "The terms ... shall have the meanings assigned to
# them in Article (1) of the Personal Data Protection Law ...".
LAW_POINTER_RE = re.compile(r"\bArticle \(?1\)? of the (?:Personal Data Protection )?Law\b")
# Sentence ends, except the full stop in "Royal Decree No. (M/19)".
SENTENCE_END_RE = re.compile(r"(?<!\bNo\.)(?<=\.)\s+(?=[A-Z])")
MAX_TERM_WORDS = 8
MIN_DEFINITION_WORDS = 3


def build_glossary(records: list[dict]) -> tuple[dict[str, dict], list[list], list[str]]:
    """Parse Article 1 records into (glossary, review rows, warnings), keeping the exact wording.

    A document whose lead-in says its terms carry the meanings of the Law's
    Article 1 gets that sentence, marked "refers_to": "LAW", as a definition of
    every term the Law defines and the document does not define itself.
    """
    glossary: dict[str, dict] = {}
    pointers: dict[str, dict] = {}
    review_rows: list[list] = []
    warnings: list[str] = []
    for record in records:
        if record["paragraph"] is None:
            sentence = next((s for s in SENTENCE_END_RE.split(record["text"]) if LAW_POINTER_RE.search(s)), None)
            if sentence and record["doc"] != "LAW":
                pointers[record["doc"]] = {"doc": record["doc"], "article": record["article"], "paragraph": None,
                                           "text": sentence, "refers_to": "LAW"}
                review_rows.append(["(every term defined in LAW Article 1)", record["doc"], "", sentence])
            continue
        match = DEFINITION_ITEM_RE.match(record["text"])
        if not match:
            warnings.append(f"{record['id']}: not in 'Term: definition' form, skipped: {record['text'][:60]!r}")
            continue
        term, definition = match["term"].strip(), match["definition"].strip()
        if len(term.split()) > MAX_TERM_WORDS:
            warnings.append(f"{record['id']}: term has more than {MAX_TERM_WORDS} words: {term!r}")
        if len(definition.split()) < MIN_DEFINITION_WORDS:
            warnings.append(f"{record['id']}: empty or very short definition for {term!r}: {definition!r}")
        entry = glossary.setdefault(normalize_term(term), {"term": term, "aliases": [], "definitions": []})
        entry["definitions"].append({"doc": record["doc"], "article": record["article"],
                                     "paragraph": record["paragraph"], "text": definition})
        review_rows.append([term, record["doc"], record["paragraph"], definition])

    doc_order = {code: i for i, code in enumerate(DOCUMENTS)}
    for entry in glossary.values():
        defined_in = {d["doc"] for d in entry["definitions"]}
        if "LAW" in defined_in:
            entry["definitions"] += [dict(p) for doc, p in pointers.items() if doc not in defined_in]
        entry["definitions"].sort(key=lambda d: doc_order[d["doc"]])
    return glossary, review_rows, warnings


def merge_aliases(glossary: dict[str, dict], aliases: dict) -> list[str]:
    """Add hand-written aliases ({"controller": ["controlling entity"]}) to the glossary; return errors."""
    errors: list[str] = []
    owner: dict[str, str] = {}
    for term, values in aliases.items():
        key = normalize_term(term)
        if key not in glossary:
            errors.append(f"{term!r} is not a glossary term")
            continue
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            errors.append(f"aliases of {term!r} must be a string or a list of strings")
            continue
        for alias in values:
            name = normalize_term(alias)
            if name in glossary:
                errors.append(f"alias {alias!r} of {term!r} is itself a glossary term")
            elif owner.get(name, key) != key:
                errors.append(f"alias {alias!r} is given to both {owner[name]!r} and {key!r}")
            else:
                owner[name] = key
                if name not in glossary[key]["aliases"]:
                    glossary[key]["aliases"].append(name)
    return errors


def load_aliases(path: Path) -> dict:
    """Read the hand-edited alias file, creating an empty one on the first run."""
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n", encoding="utf-8", newline="\n")
    aliases = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(aliases, dict):
        raise ValueError(f"{path} must hold a JSON object of term -> aliases")
    return aliases


def check_glossary(glossary: dict[str, dict], records: list[dict]) -> list[str]:
    """Report terms per document and shared terms; return errors for any definition not found verbatim."""
    by_location = {(r["doc"], r["article"], r["paragraph"]): r["text"] for r in records}
    errors = [f"{key}: {d['doc']} definition is not word for word in the source"
              for key, entry in glossary.items() for d in entry["definitions"]
              if d["text"] not in by_location.get((d["doc"], d["article"], d["paragraph"]), "")]
    for code in DOCUMENTS:
        own = sum(1 for entry in glossary.values() for d in entry["definitions"]
                  if d["doc"] == code and "refers_to" not in d)
        points = any(d["doc"] == code and "refers_to" in d for entry in glossary.values() for d in entry["definitions"])
        note = ", plus its sentence pointing back to LAW's definitions" if points else ""
        print(f"  {code:<9} {own:>3} terms{note}")
        if not own:
            print(f"  WARNING [{code}] Article {GLOSSARY_ARTICLE} has no 'Term: definition' items")
    shared = [f"{key} ({', '.join(d['doc'] for d in entry['definitions'] if 'refers_to' not in d)})"
              for key, entry in glossary.items()
              if len({d["doc"] for d in entry["definitions"] if "refers_to" not in d}) > 1]
    print(f"  defined in more than one document: {'; '.join(shared) or 'none'}")
    print(f"  aliases: {sum(len(e['aliases']) for e in glossary.values())}")
    return errors


# --------------------------------------------------------------------------
# Checks and reporting
# --------------------------------------------------------------------------

def validate_record(record: dict) -> None:
    """Refuse to write a record that later pipeline steps could not cite."""
    if (not record.get("id")
            or record.get("doc") not in DOCUMENTS
            or not isinstance(record.get("article"), int)
            or not (record.get("paragraph") is None or isinstance(record["paragraph"], int))
            or record.get("kind") not in KINDS
            or not record.get("text")):
        raise ValueError(f"invalid record: {record}")


def group_by_article(records: list[dict]) -> dict[int, list[dict]]:
    grouped: dict[int, list[dict]] = defaultdict(list)
    for record in records:
        grouped[record["article"]].append(record)
    return grouped


def check_document(doc_code: str, articles: list[Article], records: list[dict]) -> None:
    numbers = [article.number for article in articles]
    if not numbers:
        print(f"  WARNING [{doc_code}] no articles detected")
        return
    duplicates = sorted(n for n, c in Counter(numbers).items() if c > 1)
    missing = sorted(set(range(1, max(numbers) + 1)) - set(numbers))
    if duplicates:
        print(f"  WARNING [{doc_code}] duplicated article numbers: {duplicates}")
    if missing:
        print(f"  WARNING [{doc_code}] missing article numbers: {missing}")
    by_article = group_by_article(records)
    empty = sorted(n for n in numbers if n not in by_article)
    if empty:
        print(f"  WARNING [{doc_code}] articles with no text: {empty}")
    # Numbered paragraphs inside an article should run 1, 2, 3, ... without gaps.
    bad_paragraphs = []
    for number, article_records in by_article.items():
        found = []
        for r in article_records:
            found += [r["paragraph"]] if r["paragraph"] is not None else numbers_in_text(r["text"])
        if found != list(range(1, len(found) + 1)):
            bad_paragraphs.append(number)
            print(f"  WARNING [{doc_code}] Article {number}: paragraph numbers out of sequence {found}")
    if not (duplicates or missing or empty or bad_paragraphs):
        print(f"  [{doc_code}] articles 1-{max(numbers)} present, no gaps or duplicates;"
              f" paragraph numbers in sequence")


def print_sample(doc_code: str, records: list[dict], max_chars: int = 1500) -> None:
    """Print one article paragraph by paragraph, preferring a short one with several kinds."""
    by_article = list(group_by_article(records).values())
    candidates = [recs for recs in by_article
                  if any(r["paragraph"] for r in recs) and sum(len(r["text"]) for r in recs) <= max_chars]
    sample = max(candidates, key=lambda recs: len({r["kind"] for r in recs})) if candidates else by_article[0]
    first = sample[0]
    print(f"\n--- Sample: {doc_code} Article {first['article']}" + (f": {first['title']}" if first["title"] else ""))
    for record in sample:
        print(f"[{record['id']} | {record['kind']}] {record['text']}")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def prepare_document(doc_code: str, pdf_path: Path) -> list[Article]:
    lines, page_count = extract_lines(pdf_path)
    lines = remove_page_furniture(lines, page_count)
    return split_articles(doc_code, lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kb-dir", type=Path, default=ROOT / "knowledge_base", help="folder with the source PDFs")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "chunks.jsonl", help="output JSONL path")
    parser.add_argument("--kind-review", type=Path, default=ROOT / "data" / "kind_review.csv",
                        help="review CSV: corrections in reviewed_kind are applied, then the file is rewritten")
    parser.add_argument("--glossary", type=Path, default=ROOT / "data" / "glossary.json",
                        help="glossary JSON built from Article 1")
    parser.add_argument("--glossary-aliases", type=Path, default=ROOT / "data" / "glossary_aliases.json",
                        help="hand-written aliases merged into the glossary")
    parser.add_argument("--glossary-review", type=Path, default=ROOT / "data" / "glossary_review.csv",
                        help="CSV of every parsed definition, for checking against the PDFs")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    missing_files = [name for name in DOCUMENTS.values() if not (args.kb_dir / name).is_file()]
    if missing_files:
        print(f"ERROR: missing source PDFs in {args.kb_dir}: {missing_files}", file=sys.stderr)
        return 1
    unregistered = sorted(p.name for p in args.kb_dir.glob("*.pdf") if p.name not in DOCUMENTS.values())
    if unregistered:
        print(f"WARNING: skipping PDFs not listed in DOCUMENTS: {unregistered}\n")

    articles = {code: prepare_document(code, args.kb_dir / name) for code, name in DOCUMENTS.items()}
    records = {code: [r for article in doc_articles for r in article.to_records()]
               for code, doc_articles in articles.items()}
    all_records = [r for doc_records in records.values() for r in doc_records]
    # Article 1 is the glossary: it goes to glossary.json and never becomes a chunk.
    glossary_records = [r for r in all_records if r["article"] == GLOSSARY_ARTICLE]
    chunks = {code: [r for r in doc_records if r["article"] != GLOSSARY_ARTICLE]
              for code, doc_records in records.items()}
    all_chunks = [r for doc_chunks in chunks.values() for r in doc_chunks]

    try:
        aliases = load_aliases(args.glossary_aliases)
    except ValueError as exc:  # includes invalid JSON
        print(f"ERROR: {args.glossary_aliases}: {exc}", file=sys.stderr)
        return 1
    glossary, glossary_rows, glossary_warnings = build_glossary(glossary_records)
    alias_errors = merge_aliases(glossary, aliases)
    if alias_errors:
        print(f"ERROR: fix {args.glossary_aliases}; nothing written:", file=sys.stderr)
        for error in alias_errors:
            print(f"  {error}", file=sys.stderr)
        return 1

    # Keep the rules' kinds for the review file before corrections replace them.
    rule_kinds = {r["id"]: r["kind"] for r in all_chunks}
    try:
        review = load_kind_review(args.kind_review)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    kept, review_warnings, review_errors = apply_kind_review(all_chunks, review)
    if review_errors:
        print(f"ERROR: fix reviewed_kind in {args.kind_review}; nothing written:", file=sys.stderr)
        for error in review_errors:
            print(f"  {error}", file=sys.stderr)
        return 1

    print("Counts:")
    for code in DOCUMENTS:
        print(f"  {code:<9} {len(articles[code]):>3} articles, {len(chunks[code]):>3} chunks  ({DOCUMENTS[code]})")
    print(f"  total     {sum(map(len, articles.values())):>3} articles, {len(all_chunks):>3} chunks"
          f" (Article {GLOSSARY_ARTICLE} is in the glossary, not in the chunks)")
    short_lists = [r["id"] for r in all_chunks if r["paragraph"] is None and numbers_in_text(r["text"])]
    print(f"  short lists kept as one chunk: {', '.join(short_lists) or 'none'}")

    print("\nKinds:")
    for code, doc_chunks in chunks.items():
        kinds = Counter(r["kind"] for r in doc_chunks)
        print(f"  {code:<9} " + ", ".join(f"{kind} {kinds[kind]}" for kind in KINDS))

    print(f"\nKind review ({args.kind_review}):")
    if kept:
        changed = sum(kind != rule_kinds[chunk_id] for chunk_id, kind in kept.items())
        print(f"  {len(kept)} reviewed kinds applied, {changed} of them differ from the rules")
    else:
        print("  no reviews yet; type a kind in the reviewed_kind column to correct a label")
    for warning in review_warnings:
        print(f"  WARNING {warning}")

    print(f"\nGlossary ({args.glossary}):")
    glossary_errors = check_glossary(glossary, glossary_records)
    for warning in glossary_warnings:
        print(f"  WARNING {warning}")
    if glossary_errors:
        print("ERROR: glossary definitions must be word for word; nothing written:", file=sys.stderr)
        for error in glossary_errors:
            print(f"  {error}", file=sys.stderr)
        return 1

    print("\nNumbering checks:")
    for code in DOCUMENTS:
        check_document(code, articles[code], records[code])

    # Ids are the keys in the vector store, where a repeated id would silently
    # overwrite another paragraph, so nothing is written unless all are unique.
    duplicate_ids = sorted(i for i, c in Counter(r["id"] for r in all_chunks).items() if c > 1)
    if duplicate_ids:
        print(f"\nERROR: duplicate ids, {args.out} not written: {duplicate_ids}", file=sys.stderr)
        return 1
    for record in all_chunks:
        validate_record(record)
    assert_no_glossary_chunks(all_chunks)
    try:
        export_kind_review(args.kind_review, all_chunks, rule_kinds, kept)
        write_csv(args.glossary_review, GLOSSARY_REVIEW_COLUMNS, glossary_rows)
        args.glossary.parent.mkdir(parents=True, exist_ok=True)
        args.glossary.write_text(json.dumps(glossary, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8", newline="\n")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8", newline="\n") as fh:
            for record in all_chunks:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except PermissionError as exc:
        print(f"\nERROR: cannot write {exc.filename}; close it (for example in Excel) and run again", file=sys.stderr)
        return 1
    assert_no_glossary_chunks(args.out)  # re-read from disk: what the index will be built from

    print(f"\nWrote {len(all_chunks)} chunks to {args.out} (checked: no Article {GLOSSARY_ARTICLE} chunks)")
    print(f"Wrote {len(glossary)} terms to {args.glossary} and {len(glossary_rows)} rows to {args.glossary_review}")
    print(f"Wrote {len(all_chunks)} review rows to {args.kind_review}")

    for code, doc_chunks in chunks.items():
        if doc_chunks:
            print_sample(code, doc_chunks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
