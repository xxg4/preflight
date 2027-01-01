"""Find collection endpoints: Flask routes that take data from the people using an app.

Python files are parsed with ast and never run; test code is skipped. Routes are read only in files that import Flask or
a Flask extension, because FastAPI, Sanic and aiohttp write routes in Flask's @app.post("/signup") shape. A route is a
collection endpoint when it accepts POST, PUT or PATCH, or when its handler reads request input other than pagination
keys alone (E4):

- route: a method and the full path. The path starts with the url_prefix the route's blueprint is registered with, or
  created with, following imports across files the way Flask registers blueprints. When the prefix can't be told, the
  path is as the decorator writes it and a WARNING says so. A handler that accepts POST, PUT or PATCH is reported under
  those methods only, so the GET in methods=["GET", "POST"] isn't.
- line: the route decorator's.
- fields_accepted: keys read from request input in the handler's own body, in the order they're written, including keys
  of what was read from it (data["guardian"]["national_id"]). Never os.environ, headers, cookies, the session or the
  keys of a dict the handler writes.
- auth_required: a decorator from keywords.AUTH_DECORATORS sits under the route decorator, not called with optional=True.

Routes this can't read are logged as WARNINGs: add_url_rule and add_resource calls, route decorators on classes, methods
that aren't a literal list, and route decorators in a file that imports nothing from Flask. Every one of them also
reaches scan_status: agent.py lists each such file as skipped, so collection_endpoints reads partial rather than ok.
A route whose methods aren't a literal list is dropped whole,
whatever its handler reads, so it is as unread as the others. A route that isn't a collection endpoint is logged at
DEBUG with the reason.
"""

import ast
import logging
from functools import cached_property
from pathlib import PurePosixPath
from typing import NamedTuple

from scanner import keywords
from scanner.paths import is_test_file
from scanner.redact import redact

logger = logging.getLogger(__name__)

# How much of the request an expression holds: nothing, something read from request input, or request input itself.
# A key tested with "in" counts only against request input itself, because "@" in email tests a value's contents.
_NONE, _READ, _INPUT = 0, 1, 2

# What an expression refers to when telling a route's url_prefix. A blueprint is named by (source, name).
_BLUEPRINT, _APP, _MODULE, _OTHER, _UNKNOWN = "blueprint", "app", "module", "other", "unknown"
_UNKNOWN_PREFIX = object()  # a url_prefix that isn't a literal
_MAX_HOPS = 20  # names followed through imports before giving up, so imports that loop end

# Why a route went unread, as agent.py records it in scan_status.skipped: in a file that imports nothing from Flask,
# registered by a call (add_url_rule, add_resource), declared on a class (class-based views), or declared with methods
# that aren't a literal list, which drops the route whole.
UNREAD_NOT_FLASK, UNREAD_BY_CALL, UNREAD_ON_A_CLASS = "not_flask", "by_call", "on_a_class"
UNREAD_METHODS = "methods"


def find_collection_endpoints(files: dict[str, str]) -> list[dict[str, object]]:
    """Return one endpoint per collecting method and path of each Flask route, in file and line order."""
    modules = {}
    for source, text in files.items():
        if not source.endswith(".py"):
            continue
        if is_test_file(source):
            logger.debug("%s: skipped for collection endpoints (test code)", source, extra={"path": source})
            continue
        for number, line in enumerate(text.split("\n"), start=1):
            if "\N{REPLACEMENT CHARACTER}" in line:
                logger.warning(
                    "%s:%d: contains U+FFFD from undecodable bytes, so a route or request key on this line may be misread",
                    source, number, extra={"path": source, "line": number},
                )
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError) as error:
            logger.warning("%s: can't be parsed as Python 3 (%s), so its routes aren't read", source, error,
                           extra={"path": source})
            continue
        modules[source] = _Module.of(source, text, tree)
    blueprints = _Blueprints(modules)
    endpoints = []
    for module in modules.values():
        endpoints.extend(_endpoints(module, blueprints))
    return endpoints


class _Flask(NamedTuple):
    request: frozenset[str]  # names bound to flask.request: request, or its alias
    modules: frozenset[str]  # names bound to the flask package, for flask.request


def _flask_names(tree: ast.Module) -> _Flask | None:
    """Return the names a module binds to Flask, or None when it imports neither Flask nor a Flask extension."""
    imported, request, modules = False, set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported |= _is_flask(alias.name)
                if alias.name.split(".")[0] == keywords.FLASK_MODULE and (alias.asname is None or alias.name == keywords.FLASK_MODULE):
                    modules.add(alias.asname or keywords.FLASK_MODULE)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            imported |= _is_flask(node.module)
            if node.module == keywords.FLASK_MODULE:
                request.update(alias.asname or alias.name for alias in node.names if alias.name == keywords.FLASK_REQUEST)
    return _Flask(frozenset(request), frozenset(modules)) if imported else None


def _is_flask(module: str) -> bool:
    top = module.split(".")[0]
    return top == keywords.FLASK_MODULE or top.startswith(keywords.FLASK_EXTENSION_PREFIX)


class _Module(NamedTuple):
    source: str
    text: str
    tree: ast.Module
    flask: _Flask | None  # None when the file imports neither Flask nor a Flask extension
    name: str  # dotted from the repo root: app.routes, and app for app/__init__.py
    package: str  # where the module's relative imports start: app for both of those

    @classmethod
    def of(cls, source: str, text: str, tree: ast.Module) -> "_Module":
        parts = list(PurePosixPath(source).with_suffix("").parts)
        package = parts[:-1]
        name = package if parts[-1] == "__init__" else parts
        return cls(source, text, tree, _flask_names(tree), ".".join(name), ".".join(package))


def _endpoints(module: _Module, blueprints: "_Blueprints") -> list[dict[str, object]]:
    """Return a module's endpoints, warning about each route registered in a way this doesn't read.

    A file that imports nothing from Flask has no endpoints, but its routes are still warned about, so a miss is never a
    silent one: a Flask routes file that imports only its blueprint looks exactly like this.
    """
    endpoints = []
    nodes = (
        node for node in ast.walk(module.tree)
        if isinstance(node, (ast.Call, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    )
    for node in sorted(nodes, key=_position):
        if isinstance(node, ast.Call) and _name_of(node.func) in keywords.UNREAD_ROUTE_CALLS:
            _warn_unread(module.source, node.lineno, f"{_name_of(node.func)}() registers routes the scanner doesn't read",
                         recorded=UNREAD_BY_CALL, call=_name_of(node.func))
        elif isinstance(node, ast.ClassDef):
            for decorator in filter(_is_route, node.decorator_list):
                _warn_unread(module.source, decorator.lineno, "a route decorator on a class isn't read",
                             recorded=UNREAD_ON_A_CLASS if module.flask else UNREAD_NOT_FLASK)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if module.flask:
                endpoints.extend(_handler_endpoints(module, node, blueprints))
            else:
                for route in filter(_is_route, node.decorator_list):
                    _warn_unread(module.source, route.lineno,
                                 "a route decorator in a file that imports nothing from Flask isn't read",
                                 recorded=UNREAD_NOT_FLASK)
    return endpoints


def _handler_endpoints(module: _Module, handler: ast.FunctionDef | ast.AsyncFunctionDef, blueprints: "_Blueprints"):
    """Return the endpoints of one handler: each route decorator on it, under each path and method that collects."""
    routes = [
        (index, decorator, methods) for index, decorator in enumerate(handler.decorator_list)
        if _is_route(decorator) and (methods := _methods(module.source, decorator))
    ]
    if not routes:
        return []
    data = _RequestData(handler, module.flask)
    collecting = list(dict.fromkeys(
        method for _, _, methods in routes for method in methods if method in keywords.COLLECTION_METHODS
    ))
    # Without a collecting method, a handler is an endpoint by what it reads, and page=2 alone collects nothing.
    paging = not collecting and data.reads_only(keywords.PAGINATION_KEYS)
    reads = data.read and not paging
    fields = data.keys() if collecting or reads else []
    endpoints = []
    for index, decorator, methods in routes:
        auth = any(_requires_auth(below) for below in handler.decorator_list[index + 1:])
        reported = [method for method in methods if method in collecting or (not collecting and reads)]
        paths = blueprints.paths(module, decorator) if reported else [_as_written(module.text, decorator.args[0])]
        where = {"path": module.source, "line": decorator.lineno}
        for path in paths:
            for method in methods:
                route = redact(f"{method} {path}")
                if method in reported:
                    endpoints.append({
                        "route": route, "source": module.source, "line": decorator.lineno,
                        "fields_accepted": list(fields), "auth_required": auth,
                    })
                elif collecting:
                    logger.debug("%s:%d: %s isn't reported: its handler also accepts %s, which is reported instead",
                                 module.source, decorator.lineno, route, ", ".join(collecting), extra=where)
                elif paging:
                    logger.debug("%s:%d: %s isn't a collection endpoint: it accepts none of %s, and its handler reads only "
                                 "pagination keys (%s)", module.source, decorator.lineno, route,
                                 ", ".join(keywords.COLLECTION_METHODS), ", ".join(data.keys()), extra=where)
                else:
                    logger.debug("%s:%d: %s isn't a collection endpoint: it accepts none of %s, and its handler reads "
                                 "no request input", module.source, decorator.lineno, route,
                                 ", ".join(keywords.COLLECTION_METHODS), extra=where)
    return endpoints


def _is_route(decorator: ast.expr) -> bool:
    """True for a route decorator: app.route("/signup"), bp.post("/signup")."""
    return (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr in keywords.ROUTE_DECORATOR_METHODS and bool(decorator.args))


def _methods(source: str, route: ast.Call) -> tuple[str, ...]:
    """Return the methods a route decorator accepts, each once, or () with a WARNING when they can't be read."""
    method = keywords.ROUTE_DECORATOR_METHODS[route.func.attr]
    if method:
        return (method,)
    listed = next((keyword.value for keyword in route.keywords if keyword.arg == keywords.ROUTE_METHODS_KEYWORD), None)
    if listed is None:
        return keywords.ROUTE_DEFAULT_METHODS
    if isinstance(listed, (ast.List, ast.Tuple, ast.Set)) and all(
        isinstance(element, ast.Constant) and isinstance(element.value, str) for element in listed.elts
    ):
        return tuple(dict.fromkeys(element.value.upper() for element in listed.elts))
    _warn_unread(source, route.lineno, "the route's methods aren't a literal list", recorded=UNREAD_METHODS)
    return ()


def _as_written(text: str, rule: ast.expr) -> str:
    """Return a decorator's path as written: a string literal's value, or any other expression as code (f"{API}/signup")."""
    if isinstance(rule, ast.Constant) and isinstance(rule.value, str):
        return rule.value
    return " ".join((ast.get_source_segment(text, rule) or "").split())


def _requires_auth(decorator: ast.expr) -> bool:
    """True for a decorator from AUTH_DECORATORS, unless it's called with optional=True."""
    call = decorator if isinstance(decorator, ast.Call) else None
    if _name_of(call.func if call else decorator) not in keywords.AUTH_DECORATORS:
        return False
    return not any(
        keyword.arg == keywords.AUTH_OPTIONAL_KEYWORD and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
        for keyword in (call.keywords if call else ())
    )


class _Blueprints:
    """Which blueprint a route or register_blueprint call names, followed through imports, and the prefixes it adds.

    Bindings ignore scope, because apps import and register blueprints inside create_app(). A name bound to things that
    disagree is unknown, and so is anything the imports don't lead to, so a prefix is never guessed.
    """

    def __init__(self, modules: dict[str, _Module]):
        self.modules = modules
        self.sources_by_name: dict[str, list[str]] = {}  # every dotted tail of a module's name (app.routes, routes)
        self.bindings: dict[str, dict[str, list[tuple[str, object]]]] = {}  # source → name → what the module binds to it
        self.definitions: dict[tuple[str, str], list[ast.Call]] = {}  # (source, name) → the Blueprint(...) calls it holds
        self.registrations: list[tuple[str, ast.Call]] = []  # register_blueprint calls in Flask files, in file order
        for module in modules.values():
            parts = module.name.split(".")
            for start in range(len(parts)):
                self.sources_by_name.setdefault(".".join(parts[start:]), []).append(module.source)
            self.bindings[module.source] = self._bind(module)

    def paths(self, module: _Module, route: ast.Call) -> list[str]:
        """Return a route decorator's full paths: its path under each url_prefix its blueprint is registered with."""
        rule = route.args[0]
        if not (isinstance(rule, ast.Constant) and isinstance(rule.value, str)):
            return [_as_written(module.text, rule)]
        target = self.resolve(module.source, route.func.value)
        if target[0] == _BLUEPRINT:
            prefixes = self.prefixes(target[1])
        else:
            prefixes = None if target[0] == _UNKNOWN else [None]
        if prefixes is None:
            logger.warning("%s:%d: can't tell whether %s adds a url_prefix, so the path is as the decorator writes it",
                           module.source, route.lineno, ast.unparse(route.func.value),
                           extra={"path": module.source, "line": route.lineno})
            prefixes = [None]
        return list(dict.fromkeys(_joined(prefix, rule.value) for prefix in prefixes))

    def prefixes(self, blueprint: tuple[str, str], seen: frozenset = frozenset()) -> list[str | None] | None:
        """Return the url_prefixes a blueprint's routes are served under, in registration order, or None if unknown."""
        calls = self.definitions[blueprint]
        own = _url_prefix(calls[0]) if len(calls) == 1 else _UNKNOWN_PREFIX
        registered = [(source, call) for source, call in self.registrations
                      if self.resolve(source, call.args[0]) == (_BLUEPRINT, blueprint)]
        if not registered:
            return None if own is _UNKNOWN_PREFIX or self.unfollowed_registration else [own]
        prefixes = []
        for source, call in registered:
            prefix = _url_prefix(call)
            prefix = own if prefix is None else prefix
            parent = self.resolve(source, call.func.value)
            if parent[0] != _BLUEPRINT:
                outer = [None]
            elif parent[1] in seen or parent[1] == blueprint:
                outer = None  # blueprints registered on each other
            else:
                outer = self.prefixes(parent[1], seen | {blueprint})
            if prefix is _UNKNOWN_PREFIX or outer is None:
                return None
            prefixes.extend(_joined(outer_prefix, prefix) for outer_prefix in outer)
        return list(dict.fromkeys(prefixes))

    @cached_property
    def unfollowed_registration(self) -> bool:
        """True when a register_blueprint call that can't be followed could add a prefix to any blueprint."""
        return any(
            self.resolve(source, call.args[0])[0] != _BLUEPRINT
            and (_url_prefix(call) is not None or self.resolve(source, call.func.value)[0] == _BLUEPRINT)
            for source, call in self.registrations
        )

    def resolve(self, source: str, node: ast.expr, hops: int = 0) -> tuple:
        """Return what an expression refers to: (_BLUEPRINT, (source, name)), (_APP,), (_MODULE, source), (_OTHER,) or
        (_UNKNOWN,)."""
        if isinstance(node, ast.Name):
            return self.name(source, node.id, hops)
        if isinstance(node, ast.Attribute):
            owner = self.resolve(source, node.value, hops)
            if owner[0] == _MODULE:
                submodule = self.source_of(f"{self.modules[owner[1]].name}.{node.attr}")
                return (_MODULE, submodule) if submodule else self.name(owner[1], node.attr, hops + 1)
        return (_UNKNOWN,)

    def name(self, source: str, name: str, hops: int) -> tuple:
        """Return what a module binds to a name. Bindings that disagree are unknown, unless none could be a blueprint."""
        if hops > _MAX_HOPS:
            return (_UNKNOWN,)
        targets = {self.target(source, name, binding, hops) for binding in self.bindings[source].get(name, ())}
        if len(targets) == 1:
            return targets.pop()
        if targets and all(target[0] in (_APP, _MODULE, _OTHER) for target in targets):
            return (_OTHER,)
        return (_UNKNOWN,)

    def target(self, source: str, name: str, binding: tuple[str, object], hops: int) -> tuple:
        """Return what one binding of a name refers to."""
        kind, value = binding
        if kind == "assign":
            callee = _name_of(value.func) if isinstance(value, ast.Call) else None
            if callee in keywords.BLUEPRINT_CLASSES and self.modules[source].flask:
                return (_BLUEPRINT, (source, name))
            return (_APP,) if callee in keywords.FLASK_APP_CLASSES else (_OTHER,)
        if kind == "import":
            found = self.source_of(value)
            return (_MODULE, found) if found else (_UNKNOWN,)
        module, imported = value  # from module import imported
        submodule = self.source_of(f"{module}.{imported}")
        if submodule:
            return (_MODULE, submodule)
        found = self.source_of(module)
        return self.name(found, imported, hops + 1) if found else (_UNKNOWN,)

    def source_of(self, dotted: str) -> str | None:
        """Return the one collected file a dotted module name can mean, or None when it means none or several."""
        sources = self.sources_by_name.get(dotted, ())
        return sources[0] if len(sources) == 1 else None

    def _bind(self, module: _Module) -> dict[str, list[tuple[str, object]]]:
        """Return what a module binds to each name, recording its Blueprint(...) definitions and blueprint registrations."""
        bindings: dict[str, list[tuple[str, object]]] = {}
        registrations = []
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    bindings.setdefault(alias.asname or top, []).append(("import", alias.name if alias.asname else top))
            elif isinstance(node, ast.ImportFrom) and (base := _absolute(module, node)):
                for alias in node.names:
                    bindings.setdefault(alias.asname or alias.name, []).append(("from", (base, alias.name)))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        bindings.setdefault(target.id, []).append(("assign", node.value))
                        if isinstance(node.value, ast.Call) and _name_of(node.value.func) in keywords.BLUEPRINT_CLASSES:
                            self.definitions.setdefault((module.source, target.id), []).append(node.value)
            elif (module.flask and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr == keywords.REGISTER_BLUEPRINT_CALL and node.args):
                registrations.append((module.source, node))
        self.registrations.extend(sorted(registrations, key=lambda registration: _position(registration[1])))
        return bindings


def _absolute(module: _Module, node: ast.ImportFrom) -> str | None:
    """Return the module an import names, resolving a relative import from the importing module's package."""
    if not node.level:
        return node.module
    package = module.package.split(".") if module.package else []
    if node.level - 1 > len(package):
        return None
    parts = package[:len(package) - node.level + 1] + ([node.module] if node.module else [])
    return ".".join(parts) or None


def _url_prefix(call: ast.Call):
    """Return a call's url_prefix: the string, None when it gives none, or _UNKNOWN_PREFIX when it isn't a literal."""
    for keyword in call.keywords:
        if keyword.arg == keywords.URL_PREFIX_KEYWORD:
            value = keyword.value
            if isinstance(value, ast.Constant) and (value.value is None or isinstance(value.value, str)):
                return value.value
            return _UNKNOWN_PREFIX
    return _UNKNOWN_PREFIX if any(keyword.arg is None for keyword in call.keywords) else None  # **options can hold one


def _joined(prefix: str | None, path: str | None) -> str | None:
    """Join a url_prefix and a path as Flask does: /api/ and /signup give /api/signup; an empty path gives the prefix."""
    if prefix is None:
        return path
    if not path:
        return prefix
    return prefix.rstrip("/") + "/" + path.lstrip("/")


class _RequestData:
    """What one handler's own body reads from the request: whether it reads input at all, and which keys."""

    def __init__(self, handler: ast.FunctionDef | ast.AsyncFunctionDef, flask: _Flask):
        self.flask = flask
        self.nodes = [node for statement in handler.body for node in ast.walk(statement)]
        self.read = any(self.input(node) for node in self.nodes)
        self.names: dict[str, int] = {}

    def keys(self) -> list[str]:
        """Return the keys read from the request, in the order they're written, each once."""
        while self.bind():  # a name can hold what's read through a name bound later in the walk, so repeat until settled
            pass
        keys = sorted((key for node in self.nodes if (key := self.key(node))), key=_position)
        return list(dict.fromkeys(key.value for key in keys))

    def bind(self) -> bool:
        """Record how much of the request each name holds, and return whether anything changed."""
        changed = False
        for node in self.nodes:
            for name, value, most in _names_bound(node):
                level = min(self.level(value), most)
                if level > self.names.get(name, _NONE):
                    self.names[name], changed = level, True
        return changed

    def level(self, node: ast.AST) -> int:
        """Return how much of the request an expression holds: _INPUT, something _READ from it, or _NONE."""
        if self.input(node) or (
            isinstance(node, ast.Call) and _name_of(node.func) in keywords.JSON_PARSE_CALLS
            and any(self.level(argument) for argument in node.args[:1])
        ):
            return _INPUT
        if isinstance(node, ast.Name):
            return self.names.get(node.id, _NONE)
        if isinstance(node, ast.BoolOp):
            return max(self.level(value) for value in node.values)
        if isinstance(node, ast.IfExp):
            return max(self.level(node.body), self.level(node.orelse))
        if isinstance(node, ast.Subscript):
            return min(self.level(node.value), _READ)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            return min(self.level(node.func.value), _READ)
        return _NONE

    def key(self, node: ast.AST) -> ast.Constant | None:
        """Return the string key a node reads from the request: data["email"], data.get("email"), "consent" in form."""
        read = _key_read(node)
        if read is None:
            return None
        key, holder, least = read
        if isinstance(key, ast.Constant) and isinstance(key.value, str) and self.level(holder) >= least:
            return key
        return None

    def reads_only(self, allowed: tuple[str, ...]) -> bool:
        """True when request input is read, and every read is a key in ``allowed`` taken straight off it.

        request.args.get("page") counts. Input taken whole (request.args.to_dict()), held in a name (args = request.args),
        or read with a computed key could hold anything, so any of those makes this False.
        """
        holders = [
            read[1] for node in self.nodes
            if (read := _key_read(node)) and isinstance(read[0], ast.Constant) and read[0].value in allowed
        ]
        inputs = [node for node in self.nodes if self.input(node)]
        return bool(inputs) and all(any(node is holder for holder in holders) for node in inputs)

    def input(self, node: ast.AST) -> bool:
        """True for request input itself: request.form, request.get_json(), flask.request.args."""
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in keywords.REQUEST_INPUT_METHODS:
            return self.request(node.func.value)
        return isinstance(node, ast.Attribute) and node.attr in keywords.REQUEST_INPUT_ATTRIBUTES and self.request(node.value)

    def request(self, node: ast.AST) -> bool:
        """True for Flask's request: request or its alias, or flask.request."""
        if isinstance(node, ast.Name):
            return node.id in self.flask.request
        return (isinstance(node, ast.Attribute) and node.attr == keywords.FLASK_REQUEST
                and isinstance(node.value, ast.Name) and node.value.id in self.flask.modules)


def _key_read(node: ast.AST) -> tuple[ast.expr, ast.expr, int] | None:
    """Return (key, holder, least) for a node shaped like a key read, or None.

    holder["key"] and holder.get("key") read from anything at least _READ from the request; "key" in holder counts only
    against request input itself, because "@" in email tests a value's contents.
    """
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
        return node.slice, node.value, _READ
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in keywords.REQUEST_KEY_METHODS and node.args:
        return node.args[0], node.func.value, _READ
    if isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
        return node.left, node.comparators[0], _INPUT
    return None


def _names_bound(node: ast.AST):
    """Yield (name, value, most) for each name a node binds. An item of what a loop iterates holds at most something read."""
    if isinstance(node, ast.Assign):
        yield from ((target.id, node.value, _INPUT) for target in node.targets if isinstance(target, ast.Name))
    elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value and isinstance(node.target, ast.Name):
        yield node.target.id, node.value, _INPUT
    elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and isinstance(node.target, ast.Name):
        yield node.target.id, node.iter, _READ


def _warn_unread(source: str, number: int, reason: str, recorded: str | None = None, call: str | None = None) -> None:
    """Log a route this doesn't read, and say why, so agent.py can record its file in scan_status.

    recorded names why the route went unread (UNREAD_NOT_FLASK, UNREAD_BY_CALL, UNREAD_ON_A_CLASS, UNREAD_METHODS), and
    agent.py lists each such file in scan_status.skipped, so the miss reaches Agents 2 to 5 rather than only the log.
    Every unread shape is recorded: a file that imports nothing from Flask, a registration call, a class-based view,
    and a route whose methods aren't a literal list, which the finder drops whole.
    """
    logger.warning("%s:%d: %s, so collection endpoints may be missing", source, number, reason,
                   extra={"path": source, "line": number, "unread_route": recorded, "unread_call": call})


def _name_of(node: ast.AST) -> str | None:
    """The last name in a reference: login_required for auth.login_required, loads for json.loads."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _position(node: ast.AST) -> tuple[int, int]:
    return node.lineno, node.col_offset
