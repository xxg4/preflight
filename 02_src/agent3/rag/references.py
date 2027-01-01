"""Article references written in the text, such as "Article (29) of the Law".

Used by scripts/suggest_cross_refs.py to propose cross-references and by
rag/cross_refs.py to report explicit references missing from the map.

The document a reference points to is read from the words after it:

    "of the Law", "of this Law", "herein" (in LAW)   -> LAW
    "of the Implementing Regulation(s)"               -> IR
    "of this Regulation(s)"                           -> the document the text is in
    "of the Regulation(s)", or no document named      -> ambiguous, never guessed
    "of this Article"                                 -> the article itself, skipped

A reference with no document right after it takes the one of the next reference
when only paragraph numbers sit between them: in "Article (35) and Paragraph (1)
of Article (36) of this Law" both articles are in the Law.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rag.glossary import GLOSSARY_ARTICLE

ARTICLE_REF_RE = re.compile(r"\bArticles?\s*(?P<numbers>\(?\d{1,3}\)?(?:\s*(?:,|and|or)\s*\(?\d{1,3}\)?)*)", re.I)
QUALIFIER_RE = re.compile(
    r"\s*(?:herein\b|(?:of|in|under)\s+(?P<which>the|this)\s+"
    r"(?P<name>Personal Data Protection Law|Implementing Regulations?|Law|Regulations?|Article)\b)", re.I)
# Only paragraph numbers between two references, e.g. " and Paragraph (1) of ".
LINKED_GAP_RE = re.compile(
    r"\s*(?:,|and|or)\s*(?:(?:sub-?)?paragraphs?\s*\([^)]*\)(?:\s*(?:,|and|or|to)\s*\([^)]*\))*\s*of\s*)?", re.I)
SENTENCE_END_RE = re.compile(r"(?<=[.;])\s+(?=[A-Z])")


@dataclass(frozen=True)
class Reference:
    source_doc: str
    source_article: int
    source_id: str
    target_doc: str | None  # None when ambiguous
    target_article: int
    method: str  # "explicit" or "ambiguous"
    sentence: str  # the whole sentence, word for word
    excerpt: str  # a short piece of the sentence around the reference


def resolve_target_doc(qualifier: re.Match | None, current_doc: str) -> str | None:
    """Document named by a qualifier; "self" for "this Article"; None when it can't be told for sure."""
    if qualifier is None:
        return None
    if qualifier.group(0).strip().lower() == "herein":
        return current_doc
    which, name = qualifier["which"].lower(), qualifier["name"].lower()
    if name == "article":
        return "self" if which == "this" else None
    if name in ("law", "personal data protection law"):
        return "LAW" if which == "the" or current_doc == "LAW" else None
    if name.startswith("implementing regulation"):
        return "IR"
    if which == "this" and current_doc != "LAW":
        return current_doc
    return None  # "the Regulation(s)": IR or TRANSFER, not stated


def _sentence_at(text: str, position: int) -> tuple[str, int]:
    """The sentence of text containing position, and the offset where that sentence starts."""
    line_start = text.rfind("\n", 0, position) + 1
    line_end = text.find("\n", position)
    line_end = len(text) if line_end == -1 else line_end
    start = line_start
    for boundary in SENTENCE_END_RE.finditer(text, line_start, line_end):
        if boundary.start() >= position:
            return text[start:boundary.start()].rstrip(), start
        start = boundary.end()
    return text[start:line_end].rstrip(), start


def _excerpt(sentence: str, start: int, end: int, before: int = 60, after: int = 45) -> str:
    """The reference at sentence[start:end] with some words either side, cut at spaces."""
    left = 0 if start <= before else min(start, sentence.find(" ", start - before) + 1)
    if end + after >= len(sentence):
        right = len(sentence)
    else:
        space = sentence.rfind(" ", end, end + after)
        right = end + after if space == -1 else space
    return ("…" if left else "") + sentence[left:right].strip() + ("…" if right < len(sentence) else "")


def find_references(chunks: list[dict] | tuple[dict, ...]) -> list[Reference]:
    """Every numbered article reference in the chunks, skipping self-references and Article 1."""
    references: list[Reference] = []
    for chunk in chunks:
        doc, article, text = chunk["doc"], chunk["article"], chunk["text"]
        if article == GLOSSARY_ARTICLE:
            continue
        matches = list(ARTICLE_REF_RE.finditer(text))
        targets: list[str | None] = [None] * len(matches)
        # Right to left, so a reference can take the document of the one after it.
        for i in range(len(matches) - 1, -1, -1):
            match = matches[i]
            qualifier = QUALIFIER_RE.match(text, match.end())
            if qualifier:
                targets[i] = resolve_target_doc(qualifier, doc)
            elif i + 1 < len(matches) and LINKED_GAP_RE.fullmatch(text, match.end(), matches[i + 1].start()):
                targets[i] = targets[i + 1]
        for match, target_doc in zip(matches, targets):
            if target_doc == "self":
                continue
            sentence, sentence_start = _sentence_at(text, match.start())
            excerpt = _excerpt(sentence, match.start() - sentence_start, match.end() - sentence_start)
            for number in map(int, re.findall(r"\d+", match["numbers"])):
                if number == GLOSSARY_ARTICLE or (target_doc, number) == (doc, article):
                    continue
                references.append(Reference(
                    source_doc=doc, source_article=article, source_id=chunk["id"],
                    target_doc=target_doc, target_article=number,
                    method="explicit" if target_doc else "ambiguous",
                    sentence=sentence, excerpt=excerpt,
                ))
    return references
