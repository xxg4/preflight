"""Mask secrets in a snippet the moment a finder captures it.

Every finder passes each snippet, signal or route through ``redact`` before storing it, so a secret never
enters the scanner's output: not the state object, the downstream agents, the logs, the founder's
report or the OpenAI payload. Only secret values change. Names, hosts, regions, bucket names and
the rest of the line stay, because they are the evidence.

``unredacted`` is the second check, made on the payload interpret.py is about to send to OpenAI.
"""

import re

from scanner import keywords

_URL_CREDENTIALS = re.compile(r"(?<=://)[^\s/@'\"]+(?=@)")
_TOKENS = tuple(re.compile(pattern) for pattern in keywords.SECRET_TOKEN_PATTERNS)

# name = "value", name: 'value', name => "value", and annotated Python such as name: str = "value"
_QUOTED_VALUE = re.compile(
    r"""(?P<name>[A-Za-z_][\w.-]*)["']?(?:\s*:\s*[A-Za-z_][\w\[\], .|]*?)?\s*(?:=>|=|:)\s*"""
    r"""[rRbBuUfF]{0,2}(?P<quote>["'])(?P<value>[^"'\n]+)(?P=quote)"""
)
# os.getenv("NAME", "fallback") and os.environ.get("NAME", "fallback")
_ENV_FALLBACK = re.compile(
    r"""(?:getenv|environ\.get)\(\s*["'](?P<name>[^"']+)["']\s*,\s*(?P<quote>["'])(?P<value>[^"'\n]+)(?P=quote)"""
)
# ;Password=value; in connection strings and &sig=value in query strings
_INLINE_VALUE = re.compile(r"""(?<=[;&?])\s*(?P<name>[A-Za-z][\w -]*?)=(?P<value>[^;&\s"']+)""")
# NAME=value or name: value that fills the rest of a line (.env, YAML, INI, docker-compose "- NAME=value")
_UNQUOTED_VALUE = re.compile(
    r"""^\s*(?:export\s+|-\s+)?["']?(?P<name>[A-Za-z_][\w.-]*)["']?\s*[=:]\s*"""
    r"""(?P<value>[^\s"'#](?:[^"']*?[^\s"'])?)(?=\s+#.*$|\s*$)"""
)
# A run of base64/URL-safe characters, checked further in _mask_if_generated. "=" may end the run
# as padding but doesn't break it at the start, so NAME=<generated key> is still caught.
_GENERATED_CANDIDATE = re.compile(
    r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{%d,}={0,2}(?![A-Za-z0-9+/_=-])" % keywords.SECRET_SHAPE_MIN_LENGTH
)


def redact(text: str) -> str:
    """Return ``text`` with every secret value replaced by ``[REDACTED]``."""
    text = _URL_CREDENTIALS.sub(keywords.REDACTED, text)
    for token in _TOKENS:
        text = token.sub(keywords.REDACTED, text)
    for pattern in (_QUOTED_VALUE, _ENV_FALLBACK, _INLINE_VALUE):
        text = pattern.sub(_mask_if_secret_name, text)
    text = _UNQUOTED_VALUE.sub(_mask_unquoted_if_secret_name, text)
    return _GENERATED_CANDIDATE.sub(_mask_if_generated, text)


def unredacted(payload: object) -> list[str]:
    """Return the place of every string in ``payload`` that still holds something ``redact`` would mask.

    The second, independent check (C3, E8), made on what interpret.py is about to send to OpenAI. Finders redact at
    capture, so this comes back empty unless a finder skipped ``redact``: then the payload must not be sent, and the
    fix belongs in that finder. Each line is checked on its own, because a line is what ``redact`` reads. A place
    looks like ``storage_hints[1].signal``, and never includes the value, because the value is the secret. It finds
    only what ``redact`` recognises, the limit EXPECTED.md accepts for redaction itself.
    """
    found: list[str] = []
    _check(payload, "", found)
    return found


def _check(value: object, place: str, found: list[str]) -> None:
    if isinstance(value, str):
        if any(redact(line) != line for line in value.split("\n")):
            found.append(place or "(the payload)")
    elif isinstance(value, dict):
        for key, item in value.items():
            secret_key = isinstance(key, str) and redact(key) != key
            name = "(a key)" if secret_key else str(key)  # a secret-shaped key is kept out of every place under it
            here = f"{place}.{name}" if place else name
            if secret_key:
                found.append(here)
            _check(item, here, found)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _check(item, f"{place}[{index}]", found)


def _mask_if_secret_name(match: re.Match[str]) -> str:
    if not _is_secret_name(match["name"]):
        return match[0]
    start, end = match.span("value")
    return match[0][: start - match.start()] + keywords.REDACTED + match[0][end - match.start():]


def _mask_unquoted_if_secret_name(match: re.Match[str]) -> str:
    value = match["value"]
    if value.startswith(keywords.SECRET_REFERENCE_STARTS) or "(" in value or "[" in value:
        return match[0]  # an expression or reference, not a literal secret
    return _mask_if_secret_name(match)


def _mask_if_generated(match: re.Match[str]) -> str:
    token = match[0]
    if not (any(c.isupper() for c in token) and any(c.islower() for c in token) and any(c.isdigit() for c in token)):
        return token
    letters = sum(c.isalpha() for c in token)
    in_words = sum(len(run) for run in re.findall(r"[a-z]{3,}", token))
    return token if in_words / letters >= keywords.SECRET_SHAPE_MAX_WORD_SHARE else keywords.REDACTED


def _is_secret_name(name: str) -> bool:
    compact = re.sub(r"[\s_.-]", "", name).lower()
    if compact.endswith(keywords.NOT_SECRET_NAME_ENDINGS):
        return False
    if any(word in compact for word in keywords.SECRET_NAME_WORDS):
        return True
    return name.isupper() and name.endswith("_KEY")
