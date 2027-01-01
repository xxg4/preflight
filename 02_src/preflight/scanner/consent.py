"""Find consent signals: lines showing that a repo asks for consent, enforces it, can prove it, or publishes a notice.

Every collected file is read except test code and legal or documentation files, because an Apache-2.0 LICENSE says
"TERMS AND CONDITIONS". A line is evidence when it holds a searched-for term outside a comment (E5), except lines that
only repeat consent code reported elsewhere:

1. imports, which name something reported where it's defined;
2. ORM links (relationship, ForeignKey), which point at a table reported where it's defined;
3. in Python, reads of an existing record (consent.purpose), unless the read is in a condition, where it's a check.

Each line that survives gets a kind, decided here, never by the LLM:

- ui_prompt: they asked. A line in a UI file that names consent itself or sits in a form.
- server_check: they enforced it. A Python condition, raise, abort(), or the return of an if that tests consent. In
  JavaScript and TypeScript outside components, only an if on missing consent whose body rejects the request.
- storage: they can prove it. A model, table or column, a model record created, object storage, a storage-named value.
- policy_doc: a notice exists. A line naming only a privacy policy or terms, and a policy page, reported once.
- other: a term matched, but none of the above fits.

found is bool(evidence). Whether the evidence adds up to a consent mechanism is for Agents 2-5; unknowns (E10) only
records when it can't be told, using found, the kinds, and ``reads`` for a file the collector couldn't read.
"""

import ast
import fnmatch
import logging
import re
from pathlib import PurePosixPath
from typing import NamedTuple

from scanner import keywords
from scanner.paths import is_documentation, is_test_file
from scanner.redact import redact

logger = logging.getLogger(__name__)

# When one line holds words in several kinds of code, the stronger kind wins.
_KIND_RANK = {None: 0, "server_check": 1, "storage": 2}


def find_consent_signals(files: dict[str, str]) -> dict[str, object]:
    """Return the contract's consent_signals: found, evidence in file and line order, and searched_for (C6)."""
    readable = {source: text for source, text in files.items() if _is_read(source)}
    trees = {source: _parse(source, text) for source, text in readable.items() if source.endswith(".py")}
    models = frozenset(
        node.name for tree in trees.values() if tree for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and _is_model(node)
    )
    evidence = []
    for source, text in readable.items():
        lines = text.split("\n")
        for number, line in enumerate(lines, start=1):
            if "\N{REPLACEMENT CHARACTER}" in line:
                logger.warning(
                    "%s:%d: contains U+FFFD from undecodable bytes, so a consent term on this line may be missed",
                    source, number, extra={"path": source, "line": number},
                )
        tree = trees.get(source)
        kinds = _python_kinds(source, text, tree, models) if tree else _text_kinds(source, lines)
        for number, kind in sorted(_one_line_per_policy_page(source, kinds).items()):
            evidence.append({"signal": redact(lines[number - 1].strip()), "source": source, "line": number, "kind": kind})
    return {"found": bool(evidence), "evidence": evidence, "searched_for": list(keywords.CONSENT_TERMS)}


def reads(source: str) -> bool:
    """True for a file this finder reads: anything but test code and legal or documentation files (E5).

    interpret.py asks it about a file the collector couldn't read, to know whether consent evidence could have been
    lost there (E10), so this is the one place the rule lives.
    """
    return not is_test_file(source) and not is_documentation(source)


def _is_read(source: str) -> bool:
    if reads(source):
        return True
    reason = "test code" if is_test_file(source) else "legal or documentation file"
    logger.debug("%s: skipped for consent signals (%s)", source, reason, extra={"path": source})
    return False


def _parse(source: str, text: str) -> ast.Module | None:
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError) as error:
        logger.warning(
            "%s: can't be parsed as Python 3 (%s), so its consent words are matched line by line, without the "
            "import, ORM-link and read rules", source, error, extra={"path": source},
        )
        return None


def _python_kinds(source: str, text: str, tree: ast.Module, models: frozenset[str]) -> dict[int, str]:
    """Return {line: kind} for a parsed Python file, logging each line whose consent words are all skipped."""
    walker = _PythonWalker(text, models)
    for statement in tree.body:
        walker.visit(statement, _Context())
    kinds = {}
    for number, words in sorted(walker.words.items()):
        kept = [(terms, kind) for terms, skip, kind in words if skip is None]
        if kept:
            kinds[number] = _line_kind([kind for _, kind in kept], frozenset().union(*(terms for terms, _ in kept)))
        else:
            _log_skip(source, number, words[0][1])
    return kinds


class _Context(NamedTuple):
    skip: str | None = None  # why a consent word here isn't evidence: an import or an ORM link
    kind: str | None = None  # "storage" or "server_check", from the code the word sits in
    condition: bool = False  # inside a test, where reading a value is checking it


class _PythonWalker:
    """Walk a module, recording each identifier or string that holds a consent term, with its context."""

    def __init__(self, text: str, models: frozenset[str]):
        self.text, self.models = text, models
        self.words: dict[int, list[tuple[frozenset[str], str | None, str | None]]] = {}

    def word(self, line: int, text: str, context: _Context, read: bool = False) -> None:
        terms = _terms(text)
        if terms:
            skip = context.skip or ("a read of an existing record" if read and not context.condition else None)
            kind = context.kind or ("server_check" if context.condition else None)
            self.words.setdefault(line, []).append((terms, skip, kind))

    def visit(self, node: ast.AST, context: _Context) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            context = context._replace(skip="an import")
            if getattr(node, "module", None):
                self.word(node.lineno, node.module, context)
            for alias in node.names:
                self.word(alias.lineno, f"{alias.name} {alias.asname or ''}", context)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            pass  # a docstring, or any other bare string, is a comment in all but name (E5)
        elif isinstance(node, ast.ClassDef):
            inner = _stronger(context, "storage") if _is_model(node) else context
            self.decorators(node, context)
            self.word(node.lineno, node.name, inner)
            for child in node.bases + node.keywords:
                self.visit(child, context)
            for statement in node.body:
                self.visit(statement, inner)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.decorators(node, context)
            self.word(node.lineno, node.name, context)
            for child in [node.args, node.returns, *node.body]:
                if child:
                    self.visit(child, context)
        elif isinstance(node, ast.arg):
            self.word(node.lineno, node.arg, context)
            if node.annotation:
                self.visit(node.annotation, context)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if isinstance(node.value, ast.Call) and _name_of(node.value.func) in keywords.ORM_LINK_CALLS:
                context = context._replace(skip="an ORM link")  # the attribute holding the link is part of it
            elif any(_names_storage(_name_of(target) or "") for target in targets):
                context = _stronger(context, "storage")
            for child in ast.iter_child_nodes(node):
                self.visit(child, context)
        elif isinstance(node, (ast.If, ast.While)):
            self.visit(node.test, context._replace(condition=True))
            tests_consent = any(_terms(text) for text in _texts(node.test))
            for statement in node.body + node.orelse:
                rejects = tests_consent and isinstance(statement, (ast.Return, ast.Raise))
                self.visit(statement, _stronger(context, "server_check") if rejects else context)
        elif isinstance(node, ast.Assert):
            self.visit(node.test, context._replace(condition=True))
            if node.msg:
                self.visit(node.msg, _stronger(context, "server_check"))
        elif isinstance(node, ast.Raise):
            for child in ast.iter_child_nodes(node):
                self.visit(child, _stronger(context, "server_check"))
        elif isinstance(node, ast.IfExp):
            self.visit(node.test, context._replace(condition=True))
            self.visit(node.body, context)
            self.visit(node.orelse, context)
        elif isinstance(node, ast.comprehension):
            self.visit(node.target, context)
            self.visit(node.iter, context)
            for test in node.ifs:
                self.visit(test, context._replace(condition=True))
        elif isinstance(node, ast.Call):
            name = _name_of(node.func)
            if name in keywords.ORM_LINK_CALLS:
                context = context._replace(skip="an ORM link")
            elif name in keywords.STORAGE_CALLS or name in self.models:
                context = _stronger(context, "storage")
            elif name in keywords.REJECTION_CALLS:
                context = _stronger(context, "server_check")
            self.callee(node.func, context)
            for argument in node.args + node.keywords:
                self.visit(argument, context)
        elif isinstance(node, ast.keyword):
            inner = _stronger(context, "storage") if node.arg and _names_storage(node.arg) else context
            if node.arg:
                self.word(node.lineno, node.arg, inner)
            self.visit(node.value, inner)
        elif isinstance(node, ast.Name):
            self.word(node.lineno, node.id, context, read=isinstance(node.ctx, ast.Load))
        elif isinstance(node, ast.Attribute):
            self.visit(node.value, context)
            self.word(node.end_lineno, node.attr, context, read=isinstance(node.ctx, ast.Load))
        elif isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            self.string(node, context)
        else:
            if isinstance(node, (ast.Compare, ast.BoolOp)) or (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)):
                context = context._replace(condition=True)
            for child in ast.iter_child_nodes(node):
                self.visit(child, context)

    def decorators(self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef, context: _Context) -> None:
        """A decorator's name applies a check to the function (@consent_required); its arguments are ordinary values."""
        for decorator in node.decorator_list:
            call = decorator if isinstance(decorator, ast.Call) else None
            self.visit(call.func if call else decorator, context._replace(condition=True))
            for argument in (call.args + call.keywords) if call else ():
                self.visit(argument, context)

    def callee(self, func: ast.expr, context: _Context) -> None:
        """The called name is a call, not a read; the object it's called on is read (user.consents in user.consents.append)."""
        if isinstance(func, ast.Attribute):
            self.visit(func.value, context)
            self.word(func.end_lineno, func.attr, context)
        elif isinstance(func, ast.Name):
            self.word(func.lineno, func.id, context)
        else:
            self.visit(func, context)

    def string(self, node: ast.Constant | ast.JoinedStr, context: _Context) -> None:
        """Record a string's words line by line, without f-string placeholders, which are code, not text."""
        segment = ast.get_source_segment(self.text, node) or ""
        for offset, line in enumerate(segment.split("\n")):
            self.word(node.lineno + offset, re.sub(r"\{[^{}]*\}", "", line) if isinstance(node, ast.JoinedStr) else line, context)


def _stronger(context: _Context, kind: str) -> _Context:
    return context._replace(kind=max(context.kind, kind, key=_KIND_RANK.__getitem__))


def _texts(node: ast.AST):
    """Yield every identifier and string in an expression."""
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            yield child.id
        elif isinstance(child, ast.Attribute):
            yield child.attr
        elif isinstance(child, ast.Constant) and isinstance(child.value, str):
            yield child.value


_IMPORT_LINES = tuple(re.compile(pattern) for pattern in keywords.IMPORT_LINE_PATTERNS)
_FORM_TAG = re.compile(r"<(?:" + "|".join(keywords.FORM_TAGS) + r")\b", re.IGNORECASE)
_FORM_CONTAINER_OPENS = re.compile(r"<(?:" + "|".join(keywords.FORM_CONTAINER_TAGS) + r")\b", re.IGNORECASE)
_FORM_CONTAINER_CLOSES = re.compile(r"</(?:" + "|".join(keywords.FORM_CONTAINER_TAGS) + r")\s*>", re.IGNORECASE)
# name=value, name: value, "name": value, name => value
_PAIR_NAME = re.compile(r"""(?P<name>[A-Za-z_][\w.-]*)["']?\s*(?:=>|=|:)""")


def _text_kinds(source: str, lines: list[str]) -> dict[int, str]:
    """Return {line: kind} for a file read line by line: anything that isn't Python, or Python that can't be parsed."""
    ui = _matches(PurePosixPath(source).name.lower(), keywords.CONSENT_UI_FILE_PATTERNS)
    codes = _without_comments(source, lines)
    checks = _script_checks(source, codes)
    kinds, form_depth = {}, 0
    for number, code in enumerate(codes, start=1):
        in_form = form_depth > 0 or bool(_FORM_TAG.search(code))
        form_depth = max(0, form_depth + len(_FORM_CONTAINER_OPENS.findall(code)) - len(_FORM_CONTAINER_CLOSES.findall(code)))
        terms = _terms(code)
        if not terms:
            continue
        if any(pattern.search(code) for pattern in _IMPORT_LINES):
            _log_skip(source, number, "an import")
        elif ui:
            kinds[number] = "ui_prompt" if in_form or not terms <= _NOTICE_TERMS else "policy_doc"
        elif any(_names_storage(pair["name"]) for pair in _PAIR_NAME.finditer(code)):
            kinds[number] = "storage"
        elif number in checks:
            kinds[number] = "server_check"
        else:
            kinds[number] = _line_kind([None], terms)
    return kinds


_SCRIPT_STRING = re.compile(r""""(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`""")
_SCRIPT_IF = re.compile(r"(?<![\w$])if\s*\(")
_MISSING = tuple(re.compile(pattern) for pattern in keywords.JS_MISSING_PATTERNS)
_REJECTIONS = tuple(re.compile(pattern) for pattern in keywords.JS_REJECTION_PATTERNS)
_ENV_READ = re.compile(keywords.JS_ENV_READ_PATTERN)


def _script_checks(source: str, codes: list[str]) -> set[int]:
    """Return the server_check lines of a JavaScript or TypeScript file, following SCRIPT_CHECK_FILE_PATTERNS.

    An if counts when its condition, closed on its own line, names consent and checks that it's missing, and its body
    rejects the request. The if line and each body line that rejects are returned.
    """
    if not _matches(PurePosixPath(source).name.lower(), keywords.SCRIPT_CHECK_FILE_PATTERNS):
        return set()
    # Each string's contents blanked, so brackets inside it don't count and columns still match codes
    shapes = [_SCRIPT_STRING.sub(lambda string: string[0][0] + " " * (len(string[0]) - 2) + string[0][-1], code)
              for code in codes]
    checks = set()
    for number, shape in enumerate(shapes, start=1):
        for guard in _SCRIPT_IF.finditer(shape):
            close = _closing(shape, guard.end() - 1)
            if close is None:
                continue  # a condition spanning lines isn't read
            condition = _ENV_READ.sub("", codes[number - 1][guard.end():close])
            if not (_terms(condition) and any(pattern.search(condition) for pattern in _MISSING)):
                continue
            rejecting = [line for line, start, end in _script_body(shapes, number, close + 1)
                         if any(pattern.search(codes[line - 1][start:end]) for pattern in _REJECTIONS)]
            if rejecting:
                checks.update([number, *rejecting])
    return checks


def _script_body(shapes: list[str], number: int, column: int) -> list[tuple[int, int, int]]:
    """Return (line, start, end) spans of the statement after an if's condition: a { block } or a single statement."""
    while not shapes[number - 1][column:].strip():  # the body can start on the next line
        if number == len(shapes):
            return []
        number, column = number + 1, 0
    text = shapes[number - 1]
    column = len(text) - len(text[column:].lstrip())
    if text[column] != "{":
        return [(number, column, len(text))]
    spans, depth = [], 0
    for line in range(number, len(shapes) + 1):
        text = shapes[line - 1]
        for index in range(column, len(text)):
            depth += (text[index] == "{") - (text[index] == "}")
            if depth == 0:
                return spans + [(line, column, index)]
        spans.append((line, column, len(text)))
        column = 0
    return spans


def _closing(text: str, start: int) -> int | None:
    """Return the index of the ) closing the ( at start, or None when it closes on a later line."""
    depth = 0
    for index in range(start, len(text)):
        depth += (text[index] == "(") - (text[index] == ")")
        if depth == 0:
            return index
    return None


def _without_comments(source: str, lines: list[str]) -> list[str]:
    """Return each line with its comments removed, following the file type's syntax in keywords.py (E5)."""
    name = PurePosixPath(source).name.lower()
    markers, blocks = next(
        ((markers, blocks) for patterns, markers, blocks in keywords.CONSENT_COMMENT_SYNTAX if _matches(name, patterns)),
        ((), ()),
    )
    quotes = "\"'`" if markers else ""  # markup has no line comments, and its apostrophes are ordinary text
    code, closing = [], None
    for line in lines:
        kept, index, quote = [], 0, None
        while index < len(line):
            if closing:  # inside a block comment, which can span lines
                end = line.find(closing, index)
                index, closing = (len(line), closing) if end < 0 else (end + len(closing), None)
            elif quote:
                step = 2 if line[index] == "\\" else 1
                quote = None if line[index] == quote else quote
                kept.append(line[index:index + step])
                index += step
            elif line[index] in quotes:
                quote = line[index]
                kept.append(quote)
                index += 1
            elif block := next((pair for pair in blocks if line.startswith(pair[0], index)), None):
                index, closing = index + len(block[0]), block[1]
            elif any(line.startswith(marker, index) and _starts_comment(line, index, marker) for marker in markers):
                break
            else:
                kept.append(line[index])
                index += 1
        code.append("".join(kept))
    return code


def _starts_comment(line: str, index: int, marker: str) -> bool:
    """# counts only at the start of a line or after whitespace (#fragment), // never after a colon (https://)."""
    if marker == "#":
        return index == 0 or line[index - 1].isspace()
    if marker == "//":
        return index == 0 or line[index - 1] != ":"
    return True


def _one_line_per_policy_page(source: str, kinds: dict[int, str]) -> dict[int, str]:
    """A privacy policy page is one fact: keep its first consent line, as policy_doc, and log the rest."""
    if not kinds or not _is_policy_page(source):
        return kinds
    first, *rest = sorted(kinds)
    for number in rest:
        logger.debug("%s:%d: consent words on a policy page, which is reported once, at line %d", source, number, first,
                     extra={"path": source, "line": number})
    return {first: "policy_doc"}


def _is_policy_page(source: str) -> bool:
    path = PurePosixPath(source)
    if not _matches(path.name.lower(), keywords.POLICY_PAGE_FILE_PATTERNS):
        return False
    stem = path.name.split(".")[0]
    if stem.lower() in keywords.INDEX_PAGE_STEMS:
        stem = path.parent.name
    return " ".join(_normalise(stem).split()) in _POLICY_PAGE_NAMES


def _is_model(node: ast.ClassDef) -> bool:
    """True for a model class: a base named like a model's (db.Model, Base), or a body with __tablename__ or Column."""
    if any(_name_of(base) in keywords.MODEL_BASE_NAMES for base in node.bases):
        return True
    for statement in node.body:
        targets = statement.targets if isinstance(statement, ast.Assign) else [getattr(statement, "target", None)]
        if any(_name_of(target) == keywords.MODEL_TABLE_ATTRIBUTE for target in targets):
            return True
        value = getattr(statement, "value", None)
        if isinstance(value, ast.Call) and _name_of(value.func) in keywords.MODEL_BODY_CALLS:
            return True
    return False


def _name_of(node: ast.AST | None) -> str | None:
    """The last name in a reference: Model for db.Model, relationship for db.relationship."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _names_storage(name: str) -> bool:
    return re.sub(r"[\s_.-]", "", name).lower().endswith(keywords.STORAGE_RESOURCE_NAME_ENDINGS)


def _normalise(text: str) -> str:
    """Lower-case text with _, - and camelCase boundaries as spaces, and one spelling of alef, ta marbuta and alef maqsura."""
    text = re.sub(r"[_\-]", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)).lower()
    return re.sub("[أإآ]", "ا", text).replace("ة", "ه").replace("ى", "ي")


def _term_pattern(term: str) -> re.Pattern[str]:
    words = r"\s+".join(re.escape(word) for word in _normalise(term).split())
    if not term.isascii():
        return re.compile(words)  # Arabic attaches prefixes to words, so a term can sit inside a longer word
    ending = r"\w*" if term in keywords.CONSENT_TERMS_WITH_ENDINGS else ""
    return re.compile(r"\b" + words + ending + r"\b")


_TERMS = tuple((term, _term_pattern(term)) for term in keywords.CONSENT_TERMS)
_NOTICE_TERMS = frozenset(keywords.CONSENT_NOTICE_TERMS)
_POLICY_PAGE_NAMES = frozenset(" ".join(_normalise(name).split()) for name in keywords.POLICY_PAGE_NAMES)


def _terms(text: str) -> frozenset[str]:
    """Return the searched-for terms in a piece of text."""
    normal = _normalise(text)
    return frozenset(term for term, pattern in _TERMS if pattern.search(normal))


def _line_kind(kinds: list[str | None], terms: frozenset[str]) -> str:
    kind = max(kinds, key=_KIND_RANK.__getitem__)
    if kind:
        return kind
    return "policy_doc" if terms <= _NOTICE_TERMS else "other"


def _log_skip(source: str, number: int, reason: str) -> None:
    logger.debug("%s:%d: consent words only in %s, so not evidence", source, number, reason,
                 extra={"path": source, "line": number})


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern.lower()) for pattern in patterns)
