"""Find personal-data fields where SQLAlchemy models and Alembic migrations define their columns.

A field is reported on the line that defines its column, never where the name is only used
(``to_dict()``, route handlers). Confidence is decided here, not by the LLM:

- high: the name can only mean personal data, in any spelling.
- medium: the name usually means personal data and the column is on a person's record, or it's a
  transformed form (``email_hash``) of a high name.
- low: that same kind of name anywhere else, or a broad word (``name``) on a person's record.

A health word (``disease``, ``allergies``, ``العلاج``) is Health Data only on a person's record: high there, medium
hashed or encrypted, and not reported anywhere else, so a farming app's ``Crop.disease`` isn't. A health word never
makes a record a person's. The list and its source, the Law's Art. 1(13) and 1(14), are in keywords.py.

Broad words anywhere else, keys, timestamps and flags aren't reported. A record is a person's when its
class or table name says so (User, customers, المستخدمين), or when one of its own columns is high, as
``Booking.email`` makes Booking a person's record. The word lists live in keywords.py.
"""

import logging
import re

from scanner import keywords
from scanner.redact import redact

logger = logging.getLogger(__name__)

# email = db.Column(...), email: Mapped[str] = mapped_column(...), nid = db.Column("national_id", ...)
_ATTRIBUTE_COLUMN = re.compile(
    r"""^\s*(?P<name>[^\W\d]\w*)\s*(?::[^=]*)?=\s*(?:[A-Za-z_][\w.]*\.)?(?:Column|mapped_column)\("""
    r"""(?:\s*["'](?P<column>[^"']+)["'])?"""
)
# SQLAlchemy 2.0 annotation with no assignment: mobile: Mapped[str]
_ANNOTATED_COLUMN = re.compile(r"^\s*(?P<name>[^\W\d]\w*)\s*:\s*(?:[A-Za-z_][\w.]*\.)?Mapped\[[^=]*$")
# sa.Column("national_id", ...) in Alembic migrations and Core tables; one line can hold several
_NAMED_COLUMN = re.compile(r"""(?<![\w.])(?:[A-Za-z_][\w.]*\.)?Column\(\s*["'](?P<name>[^"']+)["']""")

# Which record a column belongs to: the nearest class, or the table an Alembic or Core call names
_CLASS = re.compile(r"^\s*class\s+(?P<name>\w+)\s*[(:]")
_TABLE = re.compile(r"""(?:create_table|batch_alter_table|add_column|Table)\(\s*["'](?P<name>[^"']+)["']""")
_TABLE_OPENED = re.compile(r"(?:create_table|batch_alter_table|Table)\(\s*$")
_TABLE_NAME_ON_NEXT_LINE = re.compile(r"""^\s*["'](?P<name>[^"']+)["']""")

# Words inside a name: snake_case, kebab-case, camelCase and runs of Arabic letters. Digits are dropped.
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[^\W\d_A-Za-z]+")

_TIER_RANK = {"broad": 0, "probable": 1, "health": 2, "definite": 3}
_CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}
_ONE_TIER_LOWER = {"definite": "probable", "probable": "broad", "broad": None}


def find_personal_data_fields(files: dict[str, str]) -> list[dict[str, object]]:
    """Return one finding per column definition whose name is personal data, in file and line order."""
    findings = []
    for source, text in files.items():
        if not source.endswith(".py") or not any(marker in text for marker in keywords.SQLALCHEMY_FILE_MARKERS):
            continue
        # Every column is read before any is judged, because a record's email may come after its name.
        columns = list(_columns(source, text))
        person_records = {record for _, _, record, names in columns if _is_person_record(record) or _is_high(names)}
        for number, line, record, names in columns:
            best = _best_name(names, record in person_records)
            if best:
                field, confidence = best
                findings.append({
                    "field": field, "source": source, "line": number,
                    "snippet": redact(line.strip()), "category": "", "confidence": confidence,
                })
    return findings


def _columns(source: str, text: str):
    """Yield (line number, line, record, names) for each column definition, warning about lines with U+FFFD."""
    record, table_opened = None, False
    for number, line in enumerate(text.split("\n"), start=1):
        if "\N{REPLACEMENT CHARACTER}" in line:
            logger.warning(
                "%s:%d: contains U+FFFD from undecodable bytes, so a column defined on this line may be missed",
                source, number, extra={"path": source, "line": number},
            )
        record, table_opened = _track_record(line, record, table_opened)
        for names in _column_definitions(line):
            yield number, line, record, names


def _column_definitions(line: str):
    """Yield the names of each column this line defines: the attribute, then any explicit database name."""
    attribute = _ATTRIBUTE_COLUMN.match(line)
    if attribute:
        yield [name for name in (attribute["name"], attribute["column"]) if name]
        return
    annotated = _ANNOTATED_COLUMN.match(line)
    if annotated:
        yield [annotated["name"]]
        return
    for named in _NAMED_COLUMN.finditer(line):
        yield [named["name"]]


def _track_record(line: str, record: str | None, table_opened: bool) -> tuple[str | None, bool]:
    if table_opened and (name_line := _TABLE_NAME_ON_NEXT_LINE.match(line)):
        return name_line["name"], False
    if match := (_CLASS.match(line) or _TABLE.search(line)):
        return match["name"], False
    return record, bool(_TABLE_OPENED.search(line)) or (table_opened and not line.strip())


def _best_name(names: list[str], person_record: bool) -> tuple[str, str] | None:
    best = None
    for name in names:
        classified = _classify(name)
        confidence = _confidence(*classified, person_record) if classified else None
        if confidence and (best is None or _CONFIDENCE_RANK[confidence] > _CONFIDENCE_RANK[best[1]]):
            best = (name, confidence)
    return best


def _classify(name: str) -> tuple[str, bool] | None:
    """Return (tier, stored_transformed) for a column name, or None when it isn't personal data."""
    words = _words(name)
    if not words:
        return None
    if not name.isascii():
        tier = _contained_term(words)
        return (tier, False) if tier else None
    if words[0] in keywords.FLAG_WORDS:
        rest = words[1:]
        if any(rest[start:] in _SENSITIVE for start in range(len(rest))):
            return "definite", False
        return ("health", False) if any(rest[start:] in _HEALTH for start in range(len(rest))) else None
    tier = _ending_term(words)
    if tier:
        return tier, False
    for cut in range(len(words) - 1, 0, -1):
        if all(word in keywords.TRANSFORM_WORDS for word in words[cut:]):
            tier = _ending_term(words[:cut])
            if tier:
                return tier, True
    return None


def _confidence(tier: str, stored_transformed: bool, person_record: bool) -> str | None:
    if tier == "health":
        # Health Data only on a person's record, whatever else the word could describe (keywords.HEALTH_TERMS).
        if not person_record:
            return None
        return "medium" if stored_transformed else "high"
    if stored_transformed:
        tier = _ONE_TIER_LOWER[tier]
    if tier == "definite":
        return "high"
    if tier == "probable":
        return "medium" if person_record else "low"
    if tier == "broad" and person_record:
        return "low"
    return None


def _is_high(names: list[str]) -> bool:
    """True when a column's name is high confidence even off a person's record."""
    best = _best_name(names, person_record=False)
    return best is not None and best[1] == "high"


def _is_person_record(record: str | None) -> bool:
    words = tuple(_singular(word) for word in _words(record or ""))
    return any(
        words[start:end] in _PERSON_RECORDS for start in range(len(words)) for end in range(start + 1, len(words) + 1)
    )


def _singular(word: str) -> str:
    return word[:-1] if word.endswith("s") and (word[:-1],) in _PERSON_RECORDS else word


def _ending_term(words: tuple[str, ...]) -> str | None:
    for start in range(len(words)):
        if words[start:] in _TIERS:
            return _TIERS[words[start:]]
    return None


def _contained_term(words: tuple[str, ...]) -> str | None:
    for length in range(len(words), 0, -1):
        tiers = [_TIERS[words[start:start + length]] for start in range(len(words) - length + 1)
                 if words[start:start + length] in _TIERS]
        if tiers:
            return max(tiers, key=_TIER_RANK.__getitem__)
    return None


def _words(name: str) -> tuple[str, ...]:
    return tuple(piece.lower() if piece.isascii() else _normalise_arabic(piece) for piece in _WORD.findall(name))


def _normalise_arabic(word: str) -> str:
    word = re.sub("[أإآ]", "ا", word).replace("ة", "ه").replace("ى", "ي")
    return word[2:] if word.startswith("ال") and len(word) > 3 else word


def _build_tiers() -> dict[tuple[str, ...], str]:
    tiers = {}
    for tier, terms in (
        ("broad", keywords.BROAD_TERMS),
        ("probable", keywords.PROBABLE_TERMS),
        ("health", keywords.HEALTH_TERMS),
        ("definite", keywords.DEFINITE_TERMS + keywords.SENSITIVE_TERMS),
    ):
        tiers.update({_words(term): tier for term in terms})
    return tiers


_TIERS = _build_tiers()
_SENSITIVE = frozenset(_words(term) for term in keywords.SENSITIVE_TERMS)
_HEALTH = frozenset(_words(term) for term in keywords.HEALTH_TERMS)
_PERSON_RECORDS = frozenset(_words(word) for word in keywords.PERSON_RECORD_WORDS)
