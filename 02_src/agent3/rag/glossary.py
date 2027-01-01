"""Glossary of defined terms, served from data/glossary.json.

Article 1 of LAW, IR and TRANSFER defines terms instead of stating rules. It
mentions nearly every topic, so it would match almost any query and push real
obligations out of the top results. It is therefore never embedded or searched:
data_preparation.py writes it to data/glossary.json, and agents look terms up here.

Every definition returned comes from glossary.json word for word; nothing is
generated, summarized or taken from anywhere else.
"""

from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
GLOSSARY_PATH = ROOT / "data" / "glossary.json"

# The article of every document that holds its definitions.
GLOSSARY_ARTICLE = 1


def normalize_term(term: str) -> str:
    """Glossary key form: lowercase, single spaces, no surrounding punctuation, no leading "the"."""
    term = " ".join(term.split()).lower().strip(" .,;:'\"()")
    return re.sub(r"^the\s+", "", term)


@lru_cache(maxsize=None)
def load_glossary(path: Path = GLOSSARY_PATH) -> dict[str, dict]:
    """Read and validate glossary.json. Call load_glossary.cache_clear() after rebuilding it."""
    glossary = json.loads(Path(path).read_text(encoding="utf-8"))
    for key, entry in glossary.items():
        definitions = entry.get("definitions") or []
        if (key != normalize_term(entry.get("term", ""))
                or not definitions
                or not all(d.get("doc") and d.get("text") for d in definitions)):
            raise ValueError(f"malformed glossary entry {key!r} in {path}")
    return glossary


@lru_cache(maxsize=None)
def _index(path: Path = GLOSSARY_PATH) -> tuple[dict[str, str], list[tuple[re.Pattern, str]]]:
    """Map every term and alias to its glossary key, with a whole-word pattern for each."""
    glossary = load_glossary(path)
    names = {key: key for key in glossary}
    for key, entry in glossary.items():
        for alias in entry.get("aliases", []):
            names.setdefault(normalize_term(alias), key)
    patterns = [
        # [\w-] on both sides: whole words only, and not inside hyphenated words.
        (re.compile(r"(?<![\w-])" + r"\s+".join(map(re.escape, name.split())) + r"(?![\w-])", re.IGNORECASE), key)
        for name, key in names.items()
    ]
    return names, patterns


def lookup_term(term: str) -> dict | None:
    """Return the glossary entry for a term or one of its aliases, or None if it is not defined.

    The entry is {"term", "aliases", "definitions"}, with definitions ordered
    LAW -> IR -> TRANSFER. A definition with "refers_to": "LAW" is a document's
    sentence saying its terms carry the Law's meanings; the Law's own wording is
    in the LAW definition.
    """
    names, _ = _index()
    key = names.get(normalize_term(term))
    return copy.deepcopy(load_glossary()[key]) if key else None


def find_terms(text: str) -> list[str]:
    """Glossary keys of the terms and aliases found in text, in order of first appearance.

    Matching is whole-word and case-insensitive. Longer matches are taken first
    and matches never overlap, so "Sensitive Data" is found, not "Data" inside it.
    """
    _, patterns = _index()
    candidates = [(m.start(), m.end(), key) for pattern, key in patterns for m in pattern.finditer(text)]
    taken: list[tuple[int, int, str]] = []
    for start, end, key in sorted(candidates, key=lambda c: (c[0] - c[1], c[0])):
        if all(end <= s or start >= e for s, e, _ in taken):
            taken.append((start, end, key))
    found: list[str] = []
    for _, _, key in sorted(taken):
        if key not in found:
            found.append(key)
    return found


def assert_no_glossary_chunks(source: Path | Iterable[dict]) -> None:
    """Raise if any Article 1 chunk is present.

    source is a list of records or a file of them: JSONL (data/chunks.jsonl) or
    JSON holding a list or a dict of records (e.g. the FAISS metadata).
    """
    if isinstance(source, (str, Path)):
        path = Path(source)
        content = path.read_text(encoding="utf-8")
        if path.suffix == ".jsonl":
            records = [json.loads(line) for line in content.splitlines() if line.strip()]
        else:
            data = json.loads(content)
            records = list(data.values()) if isinstance(data, dict) else data
        where = str(path)
    else:
        records, where = list(source), "records"
    leaked = [r.get("id", r) for r in records if r.get("article") == GLOSSARY_ARTICLE]
    if leaked:
        raise AssertionError(f"Article {GLOSSARY_ARTICLE} (glossary) chunks found in {where}: {leaked}")
