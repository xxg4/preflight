"""Find third-party SDKs: dependencies on services outside the app.

Reads requirements files, pyproject.toml, Pipfile, package.json, setup.py and setup.cfg. setup.py is parsed with
ast and never run. A dependency is reported only if the package
dictionary in keywords.py lists it (E3), and purpose_guess comes from that dictionary only. A listed purpose of
"unknown" is final: it marks a service outside the five purposes, and nothing upgrades it. Test-only dependency groups
and manifests inside test code are skipped. data_leaves_country stays empty for the LLM.
"""

import ast
import fnmatch
import json
import logging
import re
from pathlib import PurePosixPath

from scanner import keywords
from scanner.paths import is_test_file

logger = logging.getLogger(__name__)

# The name at the start of a requirement: boto3[crt]>=1.34 ; python_version >= "3.11", twilio @ https://..., mixpanel
# Option lines (-r base.txt) and comments never match, because a name can't start with - or #.
_REQUIREMENT_NAME = re.compile(r"^\s*(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(?:\[[^\]]*\])?\s*(?:[<>=!~;@#]|$)")
_TOML_TABLE = re.compile(r"^\s*\[\[?\s*(?P<table>[^\]]+?)\s*\]\]?\s*$")
_TOML_KEY = re.compile(r"""^\s*(?P<key>"[^"]*"|'[^']*'|[A-Za-z0-9_.-]+)\s*=\s*(?P<value>.*)$""")
_TOML_STRING = re.compile(r""""(?P<double>(?:[^"\\]|\\.)*)"|'(?P<single>[^']*)'""")
_JSON_TOKEN = re.compile(r'"(?:[^"\\\n]|\\.)*"|[{}\[\]:\n]')
_INI_SECTION = re.compile(r"^\[(?P<section>[^\]]+)\]\s*$")
_INI_KEY = re.compile(r"^(?P<key>[A-Za-z0-9_.-]+)\s*[=:]\s*(?P<value>.*)$")


def find_third_party_sdks(files: dict[str, str]) -> list[dict[str, object]]:
    """Return one SDK per listed dependency in each manifest, in file and line order."""
    sdks = []
    for source, text in files.items():
        manifest = _manifest(source)
        if manifest is None:
            continue
        if is_test_file(source):
            logger.debug("%s: skipped for SDKs (test code)", source, extra={"path": source})
            continue
        read, ecosystem = manifest
        lines = text.split("\n")
        for number, line in enumerate(lines, start=1):
            if "\N{REPLACEMENT CHARACTER}" in line:
                logger.warning(
                    "%s:%d: contains U+FFFD from undecodable bytes, so a dependency on this line may be missed",
                    source, number, extra={"path": source, "line": number},
                )
        # Sorted, because setup.py can define its lists in any order before setup() uses them.
        for name, number in sorted(read(source, lines), key=lambda dependency: dependency[1]):
            package = re.sub(r"[-_.]+", "-", name).lower() if ecosystem == "pypi" else name.lower()
            purpose = keywords.PACKAGE_PURPOSES.get(package)
            if purpose is None:
                continue
            logger.debug(
                "%s:%d: %s purpose_guess %r from the package dictionary", source, number, package, purpose,
                extra={"path": source, "line": number},
            )
            sdks.append({
                "package": package, "source": source, "line": number, "purpose_guess": purpose,
                "data_leaves_country": "",
            })
    return sdks


def _manifest(source: str):
    """Return (reader, ecosystem) for a dependency manifest, or None for any other file."""
    path = PurePosixPath(source)
    name = path.name.lower()
    if name == "package.json":
        return _package_json, "npm"
    if name == "pyproject.toml":
        return _pyproject, "pypi"
    if name == "pipfile":
        return _pipfile, "pypi"
    if name == "setup.py":
        return _setup_py, "pypi"
    if name == "setup.cfg":
        return _setup_cfg, "pypi"
    if name.endswith(".txt") and (
        any(fnmatch.fnmatchcase(name, pattern) for pattern in keywords.REQUIREMENTS_FILE_PATTERNS)
        or path.parent.name.lower() == keywords.REQUIREMENTS_FOLDER
    ):
        return _requirements, "pypi"
    return None


def _requirements(source: str, lines: list[str]):
    stem = PurePosixPath(source).stem
    if _is_test_group(stem):
        _log_test_group(source, 1, stem)
        return
    for number, line in enumerate(lines, start=1):
        if requirement := _REQUIREMENT_NAME.match(line):
            yield requirement["name"], number


def _pyproject(source: str, lines: list[str]):
    def classify(table: str) -> tuple[str | None, str | None]:
        parts = table.split(".")
        if table in keywords.PYPROJECT_PACKAGE_TABLES:
            return "packages", None
        if len(parts) == 5 and parts[:3] == ["tool", "poetry", "group"] and parts[4] == "dependencies":
            return "packages", parts[3]
        if table in keywords.PYPROJECT_GROUP_TABLES:
            return "groups", None
        if table in keywords.PYPROJECT_ARRAY_KEYS:
            return "key:" + keywords.PYPROJECT_ARRAY_KEYS[table], None
        return None, None

    return _toml_dependencies(source, lines, classify)


def _pipfile(source: str, lines: list[str]):
    return _toml_dependencies(
        source, lines, lambda table: (None, None) if table in keywords.PIPFILE_OTHER_TABLES else ("packages", table),
    )


def _toml_dependencies(source: str, lines: list[str], classify):
    """Yield (name, line) for each dependency in a TOML manifest, line by line so each keeps its line number.

    classify(table) returns what the table's keys are: "packages" (each key a package, with the table's group name),
    "groups" (each key a group holding an array of requirements), "key:NAME" (only NAME holds such an array), or None.
    """
    kind, in_array, skipping = None, False, False
    for number, raw in enumerate(lines, start=1):
        line = _without_toml_comment(raw)
        if in_array:
            if not skipping:
                yield from _requirements_in(line, number)
            in_array = "]" not in _TOML_STRING.sub("", line)
            continue
        if table := _TOML_TABLE.match(line):
            kind, group = classify(table["table"])
            if kind == "packages" and group and _is_test_group(group):
                _log_test_group(source, number, group)
                kind = None
            continue
        entry = _TOML_KEY.match(line)
        if not entry or kind is None:
            continue
        key = entry["key"].strip("\"'")
        if kind == "packages":
            yield key, number
        elif kind == "groups" or kind == "key:" + key:
            skipping = kind == "groups" and _is_test_group(key)
            if skipping:
                _log_test_group(source, number, key)
            value = entry["value"]
            if value.lstrip().startswith("["):
                if not skipping:
                    yield from _requirements_in(value, number)
                in_array = "]" not in _TOML_STRING.sub("", value)


def _setup_py(source: str, lines: list[str]):
    """Yield (name, line) from setup(install_requires=..., extras_require=...), following module-level lists."""
    try:
        tree = ast.parse("\n".join(lines))
    except (SyntaxError, ValueError) as error:
        logger.warning("%s: can't be parsed as Python 3 (%s), so its dependencies aren't read", source, error,
                       extra={"path": source})
        return
    assigned = {
        node.targets[0].id: node.value for node in tree.body
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
    }
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or getattr(call.func, "id", getattr(call.func, "attr", None)) != "setup":
            continue
        for keyword in call.keywords:
            if keyword.arg == keywords.SETUP_REQUIRES_KEY:
                yield from _setup_py_strings(keyword.value, assigned, set())
            elif keyword.arg == keywords.SETUP_TESTS_KEY:
                _log_test_group(source, keyword.value.lineno, keyword.arg)
            elif keyword.arg == keywords.SETUP_EXTRAS_KEY:
                extras = _resolve(keyword.value, assigned, set())
                for key, group in zip(extras.keys, extras.values) if isinstance(extras, ast.Dict) else ():
                    if isinstance(key, ast.Constant) and isinstance(key.value, str) and _is_test_group(key.value):
                        _log_test_group(source, key.lineno, key.value)
                    else:
                        yield from _setup_py_strings(group, assigned, set())


def _setup_py_strings(node: ast.AST, assigned: dict[str, ast.AST], seen: set[str]):
    """Yield (name, line) for each requirement string in a list, tuple, set, string or a + of those."""
    node = _resolve(node, assigned, seen)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        yield from _setup_py_strings(node.left, assigned, seen)
        yield from _setup_py_strings(node.right, assigned, seen)
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for element in node.elts:
            yield from _setup_py_strings(element, assigned, seen)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        if requirement := _REQUIREMENT_NAME.match(node.value):
            yield requirement["name"], node.lineno


def _resolve(node: ast.AST, assigned: dict[str, ast.AST], seen: set[str]) -> ast.AST:
    """Replace a module-level name with the value assigned to it, once per name so REQS = REQS + [...] can't loop."""
    while isinstance(node, ast.Name) and node.id in assigned and node.id not in seen:
        seen.add(node.id)
        node = assigned[node.id]
    return node


def _setup_cfg(source: str, lines: list[str]):
    """Yield (name, line) from [options] install_requires and [options.extras_require], dangling or ;-separated."""
    section, reading = None, False
    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        if header := _INI_SECTION.match(line):
            section, reading = header["section"].strip(), False
            continue
        if entry := _INI_KEY.match(line):
            in_options, in_extras = section == keywords.SETUP_CFG_OPTIONS_SECTION, section == keywords.SETUP_CFG_EXTRAS_SECTION
            skipped = (in_options and entry["key"] == keywords.SETUP_TESTS_KEY) or (in_extras and _is_test_group(entry["key"]))
            if skipped:
                _log_test_group(source, number, entry["key"])
            reading = not skipped and (in_extras or (in_options and entry["key"] == keywords.SETUP_REQUIRES_KEY))
            items = entry["value"].split(";")  # a one-line list separates requirements with ;
        elif line[0].isspace():
            items = [stripped]  # a dangling list has one whole requirement per line, markers included
        else:
            reading = False
            continue
        if reading:
            for item in items:
                if requirement := _REQUIREMENT_NAME.match(item):
                    yield requirement["name"], number


def _requirements_in(text: str, number: int):
    for string in _TOML_STRING.finditer(text):
        spec = string["double"] if string["double"] is not None else string["single"]
        if requirement := _REQUIREMENT_NAME.match(spec):
            yield requirement["name"], number


def _without_toml_comment(line: str) -> str:
    quote, escaped = None, False
    for index, character in enumerate(line):
        if escaped:
            escaped = False
        elif quote == '"' and character == "\\":
            escaped = True
        elif quote:
            quote = None if character == quote else quote
        elif character in "\"'":
            quote = character
        elif character == "#":
            return line[:index]
    return line


def _package_json(source: str, lines: list[str]):
    """Yield (name, line) for each key of a top-level dependencies object, tracking lines through the JSON tokens.

    section is the top-level key most recently seen; every object at depth 2 comes right after one.
    """
    number, depth, section, last_string = 1, 0, None, None
    for token in _JSON_TOKEN.finditer("\n".join(lines)):
        text = token[0]
        if text == "\n":
            number += 1
        elif text in "{[":
            depth += 1
        elif text in "}]":
            depth -= 1
        elif text == ":" and last_string:
            try:
                key = json.loads(last_string[0])
            except ValueError:
                continue
            if depth == 1:
                section = key
            elif depth == 2 and section in keywords.PACKAGE_JSON_SECTIONS:
                yield key, last_string[1]
        elif text.startswith('"'):
            last_string = (text, number)


def _is_test_group(name: str) -> bool:
    return any(word in keywords.TEST_GROUP_WORDS for word in re.split(r"[-_.]+", name.lower()))


def _log_test_group(source: str, number: int, group: str) -> None:
    logger.debug("%s:%d: skipped test-only dependency group %r", source, number, group, extra={"path": source, "line": number})
