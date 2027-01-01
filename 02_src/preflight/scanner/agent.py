"""Agent 1's six tools and the one call that runs them: ``scan_repo(path)``.

The tools follow the course's reference pattern, so the other three agents' authors recognise the
shape: each is a ``@tool`` with a docstring for its description, they are registered in
``tool_registry``, and they are called through ``tool_dispatcher``, which returns
``{'status', 'tool', 'result'}``. Two deliberate differences from the reference:

* The reference builds a ReAct agent and lets the model choose the next tool. Agent 1 does not. The
  order below is fixed in Python and the model only labels findings, once, at the end, because a
  compliance report that changes between runs of the same repo is not defensible.
* The reference's tools return strings. These return the contract's dicts and lists unchanged, so
  ``find_consent_signals.run({"files": files})`` gives exactly the ``consent_signals`` a teammate
  reading the contract expects. The contract wins over the pattern.

Nothing here discovers a finding. Each tool wraps a finder, adding only
isolation: one bad file must not cost a tool its other results, and a file that will not finish must
not cost the scan its run. What was skipped is reported in ``scan_status``, because a tool that read
40 of 41 files and a tool that read all 41 are different facts, and only one of them means "clean".

Each tool also carries a tracing guard, and refuses to start while LangSmith tracing is on, however it
is called: through ``tool_dispatcher``, which stays the course's own, directly, or from a teammate's
ReAct loop.
"""

import logging
import os
import threading
from pathlib import Path, PurePosixPath

# LangChain sends every tool's inputs and outputs to LangSmith when tracing is switched on in the
# environment, and this tool's input is the scanned repo's source code. That would put a founder's
# code, and any secret redact() did not catch, on a third party's servers: C3 forbids it and C7's
# "local folders only" rules it out. Forced off here, before langchain_core reads the environment.
# With LANGSMITH_TRACING=true and no guard, tool.run() POSTs the tool's
# arguments to api.smith.langchain.com, and a chat model's invoke() uploads its prompt the same way.
#
# This only works when it runs first. LangSmith reads these variables once and caches the answer for
# the life of the process (langsmith.utils.get_env_var is lru_cached), so in a process where anything
# used LangChain before this module was imported, setting them now changes nothing. scan_repo checks
# again at call time and refuses to run rather than upload (see _tracing_v2_is_enabled below).
TRACING_VARIABLES = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2")
os.environ.update(dict.fromkeys(TRACING_VARIABLES, "false"))

from langchain_core.tools import StructuredTool, tool  # noqa: E402 - imported after the tracing guard is in place
# Whether a LangChain run started now would be traced, read from the same cached state LangChain itself
# uses: the environment as first read, a tracing_v2_enabled() block, or an enclosing traced run. It is
# private to langchain_core, and pinned with it in requirements.txt. The public alternative,
# CallbackManager.configure(), builds a LangSmith client when tracing is on, and that client calls
# GET /info on its own: a check that itself talks to the network is no check under C7.
from langchain_core.tracers.context import _tracing_v2_is_enabled  # noqa: E402

from scanner import collect, consent, endpoints, fields, interpret, keywords, sdks, storage

logger = logging.getLogger(__name__)

# How long one file gets from one finder before it is abandoned. Catastrophic regex backtracking on a
# minified or generated file can run for hours, and a scanner that hangs is worse than one that
# reports a gap. Measured on this machine, the slowest a finder took on a single file was
# 237 ms, on a 315 KB pathological Python file, well past the collector's 200 KB limit
# (keywords.MAX_FILE_BYTES); the three fixtures' worst file was 4 ms. So this is roughly 20x the
# worst case a collected file can reach, and a repo whose every file hangs still finishes in
# 5 seconds x files per tool. Raise it before lowering it: a budget that fires on a slow machine
# turns a clean file into a "partial" the founder has to answer for.
FILE_TIME_BUDGET_SECONDS = 5.0

# The order the six tools run in, fixed here in Python and never chosen by a model. The collector runs
# first because the other five read what it returns; the rest follow the contract's own order, so the
# result is assembled in the order it is written down.
TOOL_ORDER = (
    "collect_files",
    "find_personal_data_fields",
    "find_third_party_sdks",
    "find_collection_endpoints",
    "find_consent_signals",
    "find_storage_hints",
)

# Which contract key each finder tool fills. collect_files fills repo, and keeps its own name in
# scan_status.tools because it is the one tool with no list of its own.
CONTRACT_KEYS = {
    "find_personal_data_fields": "personal_data_fields",
    "find_third_party_sdks": "third_party_sdks",
    "find_collection_endpoints": "collection_endpoints",
    "find_consent_signals": "consent_signals",
    "find_storage_hints": "storage_hints",
}

# What a tool's entry in scan_status.tools can say. "ok" and "failed" are not enough on their own:
# a tool that skipped a file it could not read looks clean to Agent 4, and a repo we failed to read
# would come back satisfied. Same reasoning as consent's searched_for (C6).
OK, PARTIAL, FAILED, NOT_RUN = "ok", "partial", "failed", "not_run"


# ---------------------------------------------------------------------------
# The tracing guard on each tool
# ---------------------------------------------------------------------------
#
# scan_repo checks for tracing before it dispatches anything, but a teammate can call a tool without it: through
# tool_dispatcher, with tool.run() or tool.invoke(), or from a ReAct loop's tool node. So each tool carries the check
# itself. It has to come before LangChain starts the run, not inside the tool's body: by the time the body executes,
# on_tool_start has already handed the arguments to every callback, the LangSmith tracer among them. As checked
# on langchain-core 1.6.3: invoke(), batch() and stream() go through run(), and their async forms through
# arun() or invoke(), so guarding run() and arun() guards them all. tool_dispatcher stays the course's word for word:
# a refusal reaches it as an exception and comes back as its error status.

class TracingIsOn(RuntimeError):
    """A tool refused to start, because LangSmith tracing would upload its arguments and its result."""


def _refuse_while_tracing(name: str) -> None:
    if not _tracing_v2_is_enabled():
        return
    raise TracingIsOn(
        f"LangSmith tracing is on in this process, so running {name} would upload the repo's files, and it did not "
        "run. Import scanner.agent before any other LangChain code runs, or start Python with LANGSMITH_TRACING=false"
    )


class _TracingGuardedTool(StructuredTool):
    """A @tool that checks for tracing before LangChain starts its run."""

    def run(self, *args, **kwargs):
        _refuse_while_tracing(self.name)
        return super().run(*args, **kwargs)

    async def arun(self, *args, **kwargs):
        _refuse_while_tracing(self.name)
        return await super().arun(*args, **kwargs)


def tracing_guard(plain: StructuredTool) -> StructuredTool:
    """Give a @tool the tracing guard, keeping everything @tool built: its name, description, schema and function."""
    return _TracingGuardedTool(**{field: getattr(plain, field) for field in type(plain).model_fields})


# ---------------------------------------------------------------------------
# The six tools
# ---------------------------------------------------------------------------

@tracing_guard
@tool
def collect_files(path: str) -> dict[str, str]:
    """Read a local folder and return {repo-relative path: text} for every file worth scanning.

    Paths use forward slashes and every line ending is \\n, so text.split("\\n")[n - 1] is line n.
    """
    return collect.collect_files(path)


@tracing_guard
@tool
def find_personal_data_fields(files: dict[str, str]) -> list[dict[str, object]]:
    """Find the personal data the app stores: one finding per column definition in a SQLAlchemy model or an Alembic migration, with its file, line, the line itself and how sure the name is."""
    return _per_file(fields.find_personal_data_fields, files, "find_personal_data_fields")


@tracing_guard
@tool
def find_third_party_sdks(files: dict[str, str]) -> list[dict[str, object]]:
    """Find who else receives the data: one finding per dependency in a manifest that sends data out of the app, such as analytics, payments, cloud storage, an external identity provider or messaging."""
    return _per_file(sdks.find_third_party_sdks, files, "find_third_party_sdks")


@tracing_guard
@tool
def find_collection_endpoints(files: dict[str, str]) -> list[dict[str, object]]:
    """Find what the app takes from the people using it: one finding per collecting Flask route, with its method, its full URL path, the request keys the handler reads and whether a sign-in check guards it."""
    return _whole_repo(endpoints.find_collection_endpoints, files, "find_collection_endpoints")


@tracing_guard
@tool
def find_consent_signals(files: dict[str, str]) -> dict[str, object]:
    """Find whether consent is asked for, enforced, provable or merely mentioned: evidence lines each labelled with what they show, and the terms that were searched for whether or not anything matched."""
    return _whole_repo(consent.find_consent_signals, files, "find_consent_signals", merge=_merge_consent)


@tracing_guard
@tool
def find_storage_hints(files: dict[str, str]) -> list[dict[str, object]]:
    """Find where the data is kept: one finding per line naming a cloud region, a database host or connection string, a storage service's host, or a bucket."""
    return _per_file(storage.find_storage_hints, files, "find_storage_hints")


tool_registry = {
    "collect_files": collect_files,
    "find_personal_data_fields": find_personal_data_fields,
    "find_third_party_sdks": find_third_party_sdks,
    "find_collection_endpoints": find_collection_endpoints,
    "find_consent_signals": find_consent_signals,
    "find_storage_hints": find_storage_hints,
}


def tool_dispatcher(tool_name: str, **kwargs):
    """Safe tool dispatcher with standardized response format."""
    if tool_name not in tool_registry:
        return {'status': 'error', 'tool': tool_name, 'error': f'Tool "{tool_name}" not found'}
    try:
        tool = tool_registry[tool_name]
        result = tool.run(kwargs) if hasattr(tool, 'run') else tool(**kwargs)
        return {'status': 'success', 'tool': tool_name, 'result': result}
    except Exception as e:
        return {'status': 'error', 'tool': tool_name, 'error': str(e)}


# ---------------------------------------------------------------------------
# Isolation: one file's problem stays that file's problem
# ---------------------------------------------------------------------------
#
# Retry belongs on the OpenAI call in interpret.py, not here, and its absence here is deliberate
# rather than forgotten. These finders are deterministic: a regex that
# crashed on a file crashes identically on the same file, just later. There is no transient failure
# to wait out, so a retry would only spend the budget twice before reaching the same answer.

def _isolated(call, budget: float):
    """Run ``call()`` with a time budget. Return ``(value, None)``, or ``(None, reason)`` if it failed.

    A Python thread cannot be stopped from outside, so a call that overruns is abandoned rather than
    killed: it keeps running, on a daemon thread that does not hold up the process at exit. That is
    still better than a scan that never returns, and the file it was reading is reported as skipped
    rather than clean.
    """
    outcome: dict[str, object] = {}

    def run() -> None:
        try:
            outcome["value"] = call()
        except Exception as error:  # noqa: BLE001 - whatever one file did, the other files still count
            outcome["error"] = error

    worker = threading.Thread(target=run, daemon=True, name="preflight-finder")
    worker.start()
    worker.join(budget)
    if worker.is_alive():
        return None, f"timeout: still running after the {budget:g}s budget, so it was abandoned"
    if "error" in outcome:
        error = outcome["error"]
        return None, f"error: {type(error).__name__}: {error}"
    if "value" not in outcome:
        # The worker died without returning or raising, which only a BaseException does.
        return None, "error: the finder stopped without returning anything"
    return outcome["value"], None


def _per_file(finder, files: dict[str, str], name: str) -> list[dict[str, object]]:
    """Run a finder that reads each file on its own: one call per file, each isolated and budgeted.

    fields.py, sdks.py and storage.py hold no state across files, so calling them a file at a time
    gives exactly what one call over the whole repo gives, and a file that crashes or hangs costs
    only its own findings.
    """
    findings: list[dict[str, object]] = []
    for source, text in files.items():
        value, reason = _isolated(lambda s=source, t=text: finder({s: t}), FILE_TIME_BUDGET_SECONDS)
        if reason:
            _skipped(name, source, reason)
        else:
            findings.extend(value)
    return findings


def _whole_repo(finder, files: dict[str, str], name: str, merge=None):
    """Run a finder whose answer depends on other files, and salvage per file if that call fails.

    consent.py and endpoints.py read the whole repo at once: a route's URL prefix comes from the file
    that registers its blueprint, and a consent model named in one file is recognised in another. So
    the repo is handed over whole, and the budget is the per-file budget times the number of files.
    If that call raises or overruns, the finder is run again a file at a time, which names the file
    to blame and keeps every other file's findings. What is lost in that fallback is the cross-file
    part: a blueprint's prefix, and a model recognised elsewhere. scan_status says so.
    """
    value, reason = _isolated(lambda: finder(dict(files)), FILE_TIME_BUDGET_SECONDS * max(len(files), 1))
    if not reason:
        return value
    _skipped(name, None, f"{reason}; reading the repo one file at a time instead, without cross-file context")
    salvaged = []
    for source, text in files.items():
        one, why = _isolated(lambda s=source, t=text: finder({s: t}), FILE_TIME_BUDGET_SECONDS)
        if why:
            _skipped(name, source, why)
        else:
            salvaged.append(one)
    return merge(salvaged) if merge else [finding for result in salvaged for finding in result]


def _merge_consent(results: list[dict[str, object]]) -> dict[str, object]:
    """Join per-file consent results back into one consent_signals dict."""
    evidence = [item for result in results for item in result["evidence"]]
    # found is bool(evidence) (E5), so a line of kind "other" still counts, and searched_for is
    # filled whether or not anything matched (C6).
    return {"found": bool(evidence), "evidence": evidence, "searched_for": list(keywords.CONSENT_TERMS)}


def _skipped(name: str, source: str | None, reason: str) -> None:
    """Log a file a tool could not read. scan_repo turns these into scan_status.skipped."""
    where = source or "the whole repo"
    logger.warning(
        "%s: skipped for %s (%s)", where, name, reason,
        extra={"path": source, "skipped_by": name, "reason": reason},
    )


# ---------------------------------------------------------------------------
# scan_repo
# ---------------------------------------------------------------------------

def scan_repo(path: str | os.PathLike[str]) -> dict[str, object]:
    """Scan a local folder and return the full state object for Agents 2 to 5.

    One call, six tools in a fixed order, one result in the shape the contract freezes. Never raises
    and never returns half a state: if the collector itself fails, the result is a valid empty state
    with the failure recorded in scan_status, because a downstream agent must always receive
    something contract-shaped. The same empty state comes back, unscanned, when LangSmith tracing is
    on in the process, because running the tools would upload the repo.

    Every path ends in ``interpret.label``, which makes the one LLM call when there is something to
    label and sets ``unknowns``, ``label_basis`` and ``scan_status.tools.interpret`` whether or not it
    does. If the call fails, ``category``, ``data_leaves_country`` and ``implication`` stay empty.
    """
    try:
        resolved = str(Path(path).resolve())
    except (OSError, ValueError) as error:
        logger.error("%r is not a usable path (%s), so nothing was scanned", path, error)
        return _empty_state(str(path), f"{type(error).__name__}: {error}")
    if _tracing_v2_is_enabled():
        # Fail closed: a failed scan is recorded as one, while an uploaded repo can't be taken back (C3, C7).
        reason = ("LangSmith tracing is on in this process, so every tool call would upload the repo's files, and "
                  "nothing was scanned. Import scanner.agent before any other LangChain code runs, or start Python "
                  "with LANGSMITH_TRACING=false")
        logger.error("%s: %s", resolved, reason)
        return _empty_state(resolved, reason)
    with _captured_skips() as records:
        collected = tool_dispatcher("collect_files", path=str(path))
        if collected["status"] == "error":
            logger.error("%s: the collector failed (%s), so nothing was scanned", resolved, collected["error"])
            return _empty_state(resolved, collected["error"])
        files = collected["result"]
        results = {name: tool_dispatcher(name, files=files) for name in TOOL_ORDER[1:]}

    skipped = _skip_entries(records, files)
    state = {
        "repo": {
            "path": resolved,
            "commit_sha": None,  # None for a local folder: reading a real one would need git (C7)
            "languages": _languages(files),
            "files_scanned": len(files),
        },
        "scan_status": {
            "tools": {"collect_files": _collector_status(skipped)}
            | {CONTRACT_KEYS[name]: _tool_status(results[name], skipped, CONTRACT_KEYS[name], len(files))
               for name in TOOL_ORDER[1:]},
            "skipped": skipped,
        },
        "label_basis": {},  # interpret.label sets it, the same on every run
        "personal_data_fields": _result(results, "find_personal_data_fields", []),
        "third_party_sdks": _result(results, "find_third_party_sdks", []),
        "collection_endpoints": _result(results, "find_collection_endpoints", []),
        "consent_signals": _result(
            results, "find_consent_signals",
            {"found": False, "evidence": [], "searched_for": list(keywords.CONSENT_TERMS)},
        ),
        "storage_hints": _result(results, "find_storage_hints", []),
        "unknowns": [],  # interpret.label computes it by E10, in Python, whether or not the LLM is called
    }
    return interpret.label(_gated(state), files)


def _result(results: dict[str, dict], name: str, empty):
    """The tool's result, or an empty one of the right shape when the dispatcher returned an error."""
    dispatched = results[name]
    if dispatched["status"] == "error":
        logger.error("%s failed (%s), so its findings are empty: that is a failure, not a clean repo",
                     name, dispatched["error"])
        return empty
    return dispatched["result"]


def _tool_status(dispatched: dict, skipped: list[dict], key: str, files_scanned: int) -> str:
    """ok when the tool read everything, partial when it read some of it, failed when it read none."""
    if dispatched["status"] == "error":
        return FAILED
    mine = [entry for entry in skipped if entry["tool"] == key]
    if not mine:
        return OK
    # Every file skipped means nothing was read, which is a failure however it is reported. Files are counted once,
    # because one file can hold routes unread for two reasons, and each reason is its own entry.
    if files_scanned and len({entry["source"] for entry in mine if entry["source"]}) >= files_scanned:
        return FAILED
    return PARTIAL


def _collector_status(skipped: list[dict]) -> str:
    return PARTIAL if any(entry["tool"] == "collect_files" for entry in skipped) else OK


def _skip_entries(records: list[logging.LogRecord], files: dict[str, str]) -> list[dict[str, object]]:
    """Turn the run's warnings into scan_status.skipped: every file the scan could not fully read.

    Three sources, all already logged rather than returned, because the contract has no room for them
    and everything outside it goes to stderr. A tool's own skips carry ``skipped_by``. The
    collector's are its WARNINGs: whether the file it names came back tells them apart, so no message
    text is matched. A file it dropped is ``unreadable``; one it kept with undecodable bytes replaced
    by U+FFFD is ``undecodable``, which is still a file the scan read only in part. And endpoints.py
    marks each route it knows it didn't read -- in a file that imports nothing from Flask, registered
    by add_url_rule or add_resource, declared on a class, or declared with methods that aren't a
    literal list -- which makes that file ``unreadable``
    for collection_endpoints: one entry per file and reason, naming each line, however many times the
    finder ran over it.
    """
    entries, unread_routes = [], {}
    for record in records:
        name = getattr(record, "skipped_by", None)
        source = getattr(record, "path", None)
        if name:
            entries.append({"tool": CONTRACT_KEYS.get(name, name), "source": source, "reason": record.reason})
        elif getattr(record, "unread_route", None):
            unread_routes.setdefault((source, record.unread_route), {})[record.line] = getattr(record, "unread_call", None)
        elif record.name == collect.logger.name and source is not None:
            cause = "undecodable" if source in files else "unreadable"
            entries.append({
                "tool": "collect_files", "source": source,
                "reason": f"{cause}: {record.getMessage().removeprefix(f'{source}: ')}",
            })
    for (source, why), lines in unread_routes.items():
        entries.append({"tool": CONTRACT_KEYS["find_collection_endpoints"], "source": source,
                        "reason": _unread_route_reason(why, lines)})
    return entries


def _unread_route_reason(why: str, lines: dict[int, str | None]) -> str:
    """The skipped entry's reason for the routes one file holds unread for one reason, naming each line."""
    listed = ", ".join(str(line) for line in sorted(lines))
    one = len(lines) == 1
    if why == endpoints.UNREAD_NOT_FLASK:
        routes = f"a route decorator on line {listed} isn't" if one else f"route decorators on lines {listed} aren't"
        return f"unreadable: {routes} read, because the file imports nothing from Flask"
    if why == endpoints.UNREAD_METHODS:
        routes = f"a route on line {listed} isn't" if one else f"routes on lines {listed} aren't"
        return f"unreadable: {routes} read, because {'its' if one else 'their'} methods aren't a literal list"
    if why == endpoints.UNREAD_ON_A_CLASS:
        routes = (f"a route decorator on a class on line {listed} isn't" if one
                  else f"route decorators on classes on lines {listed} aren't")
        return f"unreadable: {routes} read"
    calls = " and ".join(f"{call}()" for call in sorted({call for call in lines.values() if call}))
    routes = (f"a route registered by {calls} on line {listed} isn't" if one
              else f"routes registered by {calls} on lines {listed} aren't")
    return f"unreadable: {routes} read"


def _languages(files: dict[str, str]) -> list[str]:
    """The languages the repo is written in, from the collected file names, sorted and without repeats."""
    found = {keywords.FILE_LANGUAGES.get(PurePosixPath(source).suffix.lower()) for source in files}
    return sorted(language for language in found if language)


def _empty_state(resolved: str, error: str) -> dict[str, object]:
    """A valid, empty, contract-shaped state for a scan that could not start.

    The five finders never ran, so they are ``not_run`` rather than ``ok``: an empty list from a tool
    that never ran must not read as a repo with nothing in it. ``searched_for`` is filled even here,
    because absence is a finding (C6). It still goes through ``interpret.label``, which has nothing to
    label and so calls nothing, but sets ``unknowns`` (all four) and ``label_basis``.
    """
    return interpret.label({
        "repo": {"path": resolved, "commit_sha": None, "languages": [], "files_scanned": 0},
        "scan_status": {
            "tools": {"collect_files": FAILED} | {key: NOT_RUN for key in CONTRACT_KEYS.values()},
            "skipped": [{"tool": "collect_files", "source": None, "reason": f"error: {error}"}],
        },
        "label_basis": {},
        "personal_data_fields": [],
        "third_party_sdks": [],
        "collection_endpoints": [],
        "consent_signals": {"found": False, "evidence": [], "searched_for": list(keywords.CONSENT_TERMS)},
        "storage_hints": [],
        "unknowns": [],
    }, {})


# ---------------------------------------------------------------------------
# The last gate before the state leaves Agent 1
# ---------------------------------------------------------------------------

def _gated(state: dict[str, object]) -> dict[str, object]:
    """Drop and log every finding without a usable ``source`` and ``line`` (C2).

    The finders enforce this themselves; this is the last place to catch a finding that slipped
    through, because a finding a later agent cannot trace back to a file and a line is a claim
    against a founder with nothing behind it.
    """
    for key in ("personal_data_fields", "third_party_sdks", "collection_endpoints", "storage_hints"):
        state[key] = _keep_traceable(state[key], key)
    signals = state["consent_signals"]
    signals["evidence"] = _keep_traceable(signals["evidence"], "consent_signals.evidence")
    signals["found"] = bool(signals["evidence"])  # re-derived, in case the gate dropped the last line (E5)
    return state


def _keep_traceable(findings: list[dict], where: str) -> list[dict]:
    kept = []
    for finding in findings:
        source, line = finding.get("source"), finding.get("line")
        if not isinstance(source, str) or not source:
            logger.warning("%s: dropped a finding with no source (%r)", where, finding)
            continue
        # bool is an int in Python, and line=True is not line 1.
        if isinstance(line, bool) or not isinstance(line, int) or line < 1:
            logger.warning("%s: dropped a finding whose line is not a 1-based integer (%r)", where, finding)
            continue
        if "\\" in source:
            # Kept, because the evidence is real and dropping it would be a false negative, but a
            # backslash means some finder built a path by hand instead of using the collector's.
            logger.warning("%s: %s is not repo-relative with forward slashes (C2)", where, source)
        kept.append(finding)
    return kept


# ---------------------------------------------------------------------------
# Catching what the tools log
# ---------------------------------------------------------------------------

class _SkipRecorder(logging.Handler):
    """Keeps the WARNINGs that name a file the scan could not fully read."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        if (hasattr(record, "skipped_by") or record.name == collect.logger.name
                or getattr(record, "unread_route", None)):
            self.records.append(record)


class _captured_skips:
    """Collect the scanner's skip WARNINGs for the length of one scan, then put logging back.

    The scanner logger's level is lowered to WARNING for the duration if a caller had raised it,
    because a caller who quietens the logs should not also lose the record of what was not read.
    """

    def __enter__(self) -> list[logging.LogRecord]:
        self.logger = logging.getLogger(collect.logger.name.split(".")[0])
        self.level = self.logger.level
        if self.logger.getEffectiveLevel() > logging.WARNING:
            self.logger.setLevel(logging.WARNING)
        self.handler = _SkipRecorder()
        self.logger.addHandler(self.handler)
        return self.handler.records

    def __exit__(self, *_: object) -> None:
        self.logger.removeHandler(self.handler)
        self.logger.setLevel(self.level)
