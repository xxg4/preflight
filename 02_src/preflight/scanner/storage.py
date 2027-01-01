"""Find storage hints: lines that say where a repo keeps its data.

A line is a hint when it holds a cloud region code, a database or storage host, or the literal name of a
bucket or other storage resource. Code and configuration are read, application code included, so a region hard-coded
as a fallback counts. Three kinds of file are not: test code; legal and
documentation files, by consent.py's own rule, paths.is_documentation, because a deployment guide's example
DATABASE_URL is an illustration, not where data lives (flask-base's docs/deploy.md:149); and page markup and
stylesheets, paths.is_markup, because a template's <img src="https://s3.amazonaws.com/..."> shows a picture from
someone's bucket. Hosts that only resolve on one machine or network (localhost, 127.0.0.1, a docker-compose service
called db) aren't hints, and neither are commented-out lines or values read from the environment.
Hints are reported, not judged: ``implication`` stays empty for the LLM.

``region_facts`` resolves the region codes on a hint's line for interpret.py, with the provider-keyed tables in
keywords.py. A code resolves only together with its provider: AWS's me-central-1 is the UAE and Alibaba Cloud's
is Riyadh, and a region that is announced but not live never counts as in the Kingdom.

``is_api_region_header`` tells a hint whose region is where an API call is processed from one that says where data is
kept, for Agent 4's sentences: microblog's translator sends post text to Azure's westus, and keeps nothing there.
"""

import fnmatch
import logging
import re
from pathlib import PurePosixPath

from scanner import keywords
from scanner.paths import is_documentation, is_markup, is_test_file
from scanner.redact import redact

logger = logging.getLogger(__name__)

# An availability-zone suffix: eu-west-1a, me-central2-b
_ZONE = r"(?:[a-f]|-[a-f])?"

# Connection strings: postgresql://user:password@host:5432/db, jdbc:mysql://host/db, mongodb+srv://host, s3://bucket
_URL = re.compile(r"(?i)(?<![a-z0-9+.-])(?P<scheme>[a-z][a-z0-9+.-]*)://(?:[^\s/@'\"]*@)?(?P<host>[a-z0-9._-]+)")
# Any dotted host name on a line, such as EndpointSuffix=core.windows.net
_HOST = re.compile(r"(?i)(?<![a-z0-9.-])(?P<host>[a-z0-9-]+(?:\.[a-z0-9-]+)+)(?![a-z0-9-]|\.[a-z0-9])")
_LOOPBACK_OR_UNSPECIFIED = re.compile(r"127(?:\.\d{1,3}){3}|0\.0\.0\.0")

# name = "value", "name": "value", name("value"), name: str = "value"
_QUOTED_PAIR = re.compile(
    r"""(?P<name>[A-Za-z_][\w.-]*)["']?(?:\s*:\s*[A-Za-z_][\w\[\], .|]*?)?\s*(?:=>|=|:|\()\s*"""
    r"""[rRbBuU]?(?P<quote>["'])(?P<value>[^"'\n]*)(?P=quote)"""
)
# NAME=value, name: value, export NAME=value, ENV NAME=value, - NAME=value (on a stripped line)
_UNQUOTED_PAIR = re.compile(
    r"""^(?:export\s+|ENV\s+|-\s+)?["']?(?P<name>[A-Za-z_][\w.-]*)["']?\s*[=:]\s*(?P<value>[^\s"'#]+)\s*(?:#.*)?$"""
)
# A Kubernetes env entry names its variable on the line before its value: "- name: S3_BUCKET", then "value: ..."
_KUBERNETES_ENV_NAME = re.compile(r"""^-\s*name:\s*["']?(?P<name>[\w.-]+)["']?\s*$""")
_TERRAFORM_BLOCK = re.compile(r'^\s*(?:provider|resource|data)\s+"(?P<name>[\w-]+)"')

# Words inside a line: AWS_REGION is aws and region, boto3.client is boto3 and client, S3Client is s3 and client
_WORD = re.compile(r"[A-Z]+[0-9]*(?![a-z])|[A-Z]?[a-z]+[0-9]*|[0-9]+")


def find_storage_hints(files: dict[str, str]) -> list[dict[str, object]]:
    """Return one hint per line that says where data is kept, in file and line order."""
    hints = []
    for source, text in files.items():
        reason = _not_read_because(source)
        if reason:
            logger.debug("%s: skipped for storage hints (%s)", source, reason, extra={"path": source})
            continue
        unquoted_values_are_literal = _unquoted_values_are_literal(source)
        previous = ""
        for number, line in enumerate(text.split("\n"), start=1):
            if "\N{REPLACEMENT CHARACTER}" in line:
                logger.warning(
                    "%s:%d: contains U+FFFD from undecodable bytes, so a storage hint on this line may be missed",
                    source, number, extra={"path": source, "line": number},
                )
            stripped = line.strip()
            if (stripped and not stripped.startswith(keywords.COMMENT_PREFIXES)
                    and _is_storage_hint(source, stripped, previous, unquoted_values_are_literal)):
                hints.append({"signal": redact(stripped), "source": source, "line": number, "implication": ""})
            previous = stripped
    return hints


def _not_read_because(source: str) -> str:
    """Why this file isn't read for storage hints, or "" when it is: only code and configuration are."""
    if is_test_file(source):
        return "test code"
    if is_documentation(source):
        return "legal or documentation file"
    if is_markup(source):
        return "page markup or a stylesheet"
    return ""


def is_api_region_header(signal: str) -> bool:
    """True when a hint's line names a request header that sets where an API call is processed (API_REGION_HEADERS).

    The data on such a line is sent to the region to be processed, not kept there, so Agent 4 says "sent to" rather
    than "kept at".
    """
    lowered = str(signal).lower()
    return any(header.lower() in lowered for header in keywords.API_REGION_HEADERS)


def region_facts(files: dict[str, str], source: str, line: int) -> list[dict[str, str | None]]:
    """Resolve each region code on one line of a collected file.

    For interpret.py to hand the LLM, so it never has to work out where a code is. Not a finding, and never
    part of scan_repo's output.
    """
    lines = files[source].split("\n")
    facts = []
    for code, providers in _regions(source, lines[line - 1]):
        provider = _provider(providers, source, lines, line)
        status, detail = resolve_region(provider, code)
        facts.append({"region": code, "provider": provider, "status": status, "detail": detail})
    return facts


def resolve_region(provider: str | None, code: str) -> tuple[str, str | None]:
    """Say whether a provider's region code keeps data in Saudi Arabia.

    Returns ("in_kingdom", city), ("announced_not_live", expected launch), ("not_in_kingdom", None) or
    ("unknown", None). Without a provider there is no answer, whatever the code.
    """
    live = keywords.LIVE_SAUDI_REGIONS.get(provider)
    announced = keywords.ANNOUNCED_SAUDI_REGIONS.get(provider)
    if live and code in live:
        return "in_kingdom", live[code]
    if announced and code in announced["unverified_codes"]:
        return "announced_not_live", announced["expected"]
    if live or announced:
        # The tables list every Saudi region these providers have, live or announced.
        return "not_in_kingdom", None
    return "unknown", None


def _is_storage_hint(source: str, line: str, previous: str, unquoted_values_are_literal: bool) -> bool:
    return bool(
        _regions(source, line)
        or any(_is_datastore_url(url) for url in _URL.finditer(line))
        or any(_is_storage_service(host["host"]) for host in _HOST.finditer(line))
        or any(_names_storage(name, value) for name, value in _pairs(line, previous, unquoted_values_are_literal))
    )


def _regions(source: str, line: str) -> list[tuple[str, tuple[str, ...]]]:
    """Return (code, providers that use its shape) for each distinct region code on a line."""
    found = [_code_and_providers(match[0]) for match in _REGION.finditer(line)]
    if PurePosixPath(source).name.lower() == "vercel.json":
        found += [(match[0], ("vercel",)) for match in _VERCEL_REGION.finditer(line)]
    return list(dict.fromkeys(found))


def _code_and_providers(token: str) -> tuple[str, tuple[str, ...]]:
    code = token.lower()
    if code in _REGION_IDS:
        return code, (_REGION_IDS[code],)
    for shape, providers in keywords.REGION_SHAPES:
        if zoned := re.fullmatch(f"({shape}){_ZONE}", code):
            return zoned[1], providers
    raise ValueError(f"not a region code: {token}")


def _provider(providers: tuple[str, ...], source: str, lines: list[str], number: int) -> str | None:
    """Pick the provider named nearest a code whose shape several providers share, or None if unclear."""
    if len(providers) == 1:
        return providers[0]
    for scope in (lines[number - 1], _terraform_block(source, lines, number), "\n".join(lines)):
        words = {word.lower() for word in _WORD.findall(scope)}
        named = [provider for provider in providers if words & set(keywords.AWS_SHAPE_PROVIDER_WORDS[provider])]
        if named:
            return named[0] if len(named) == 1 else None
    return None


def _terraform_block(source: str, lines: list[str], number: int) -> str:
    """Return the name of the provider, resource or data block a Terraform line sits in, such as aws_s3_bucket."""
    if not source.endswith(".tf"):
        return ""
    for line in reversed(lines[:number - 1]):
        if block := _TERRAFORM_BLOCK.match(line):
            return block["name"]
    return ""


def _is_datastore_url(url: re.Match) -> bool:
    scheme = url["scheme"].lower().split("+")[0]
    if scheme in keywords.OBJECT_STORAGE_URL_SCHEMES:
        return len(url["host"]) >= 3 and any(character.isalpha() for character in url["host"])
    return scheme in keywords.DATASTORE_URL_SCHEMES and _is_locating(url["host"])


def _is_storage_service(host: str) -> bool:
    host = host.lower()
    return any(host == suffix or host.endswith("." + suffix) for suffix in keywords.STORAGE_HOST_SUFFIXES)


def _is_locating(host: str) -> bool:
    """False for hosts that say nothing about where data lives: loopback, one-machine or one-network names, examples."""
    host = host.lower()
    if "." not in host or _LOOPBACK_OR_UNSPECIFIED.fullmatch(host):
        return False
    return not any(host == domain or host.endswith("." + domain) for domain in keywords.NON_LOCATING_DOMAINS)


def _pairs(line: str, previous: str, unquoted_values_are_literal: bool) -> list[tuple[str, str]]:
    """Return (name, value) for each name-value pair on a stripped line."""
    pairs = [(pair["name"], pair["value"]) for pair in _QUOTED_PAIR.finditer(line)]
    if unquoted_values_are_literal and (pair := _UNQUOTED_PAIR.match(line)):
        pairs.append((pair["name"], pair["value"]))
    env = _KUBERNETES_ENV_NAME.match(previous)
    return [(env["name"] if env and name == "value" else name, value) for name, value in pairs]


def _names_storage(name: str, value: str) -> bool:
    compact = re.sub(r"[\s_.-]", "", name).lower()
    if compact.endswith(keywords.DATASTORE_HOST_NAME_ENDINGS):
        return _is_locating(value.rsplit(":", 1)[0]) and not _points_elsewhere(value)
    if compact.endswith(keywords.STORAGE_RESOURCE_NAME_ENDINGS):
        return len(value) >= 3 and any(character.isalpha() for character in value) and not _points_elsewhere(value)
    return False


def _points_elsewhere(value: str) -> bool:
    return any(character in keywords.NOT_LITERAL_VALUE_CHARACTERS for character in value)


def _unquoted_values_are_literal(source: str) -> bool:
    name = PurePosixPath(source).name.lower()
    return any(fnmatch.fnmatchcase(name, pattern.lower()) for pattern in keywords.UNQUOTED_VALUE_FILE_PATTERNS)


def _build_region_ids() -> dict[str, str]:
    """Map each region ID with a shape of its own to its provider, including the Saudi IDs from the tables."""
    ids = {code: provider for provider, codes in keywords.REGION_IDS.items() for code in codes}
    table_codes = [(provider, code) for provider, regions in keywords.LIVE_SAUDI_REGIONS.items() for code in regions]
    table_codes += [(provider, code) for provider, announced in keywords.ANNOUNCED_SAUDI_REGIONS.items()
                    for code in announced["unverified_codes"]]
    for provider, code in table_codes:
        # A code in a shared shape (Alibaba's me-central-1) must still go through the provider check.
        if not any(re.fullmatch(shape, code) for shape, _ in keywords.REGION_SHAPES):
            ids[code] = provider
    return ids


_REGION_IDS = _build_region_ids()
_REGION = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    + "|".join(re.escape(code) for code in sorted(_REGION_IDS, key=len, reverse=True))
    + "|" + "|".join(f"(?:{shape}){_ZONE}" for shape, _ in keywords.REGION_SHAPES)
    + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_VERCEL_REGION = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(keywords.VERCEL_REGIONS) + r")(?![A-Za-z0-9])")
