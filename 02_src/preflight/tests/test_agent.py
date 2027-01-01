"""agent.py: the six tools, the dispatcher, and scan_repo.

Expected values are copied from EXPECTED.md. The assembly tests state the thing that matters most
about this module: scan_repo adds nothing to what the six tools return and loses nothing from it.
"""

import asyncio
import copy
import inspect
import logging
import os
import shutil
import time
from pathlib import Path

import pytest

from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS, write_bytes
from scanner import agent, collect, consent, endpoints, fields, keywords, sdks, storage

# After scanner.agent, whose import-time guard has to run before anything reads LangChain's tracing settings.
from langchain_core.callbacks import BaseCallbackHandler  # noqa: E402
from langchain_core.tools import StructuredTool, tool  # noqa: E402

FIXTURES = pytest.mark.parametrize("root", [BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS],
                                   ids=["broken_shop", "clean_shop", "clean_shop_js"])

CONTRACT_KEYS = ["repo", "scan_status", "label_basis", "personal_data_fields", "third_party_sdks",
                 "collection_endpoints", "consent_signals", "storage_hints", "unknowns"]
FINDER_TOOLS = ["collect_files", "personal_data_fields", "third_party_sdks", "collection_endpoints", "consent_signals",
                "storage_hints"]


def finders(files):
    """What the five finders return on their own, keyed by the contract key each fills."""
    return {
        "personal_data_fields": fields.find_personal_data_fields(files),
        "third_party_sdks": sdks.find_third_party_sdks(files),
        "collection_endpoints": endpoints.find_collection_endpoints(files),
        "consent_signals": consent.find_consent_signals(files),
        "storage_hints": storage.find_storage_hints(files),
    }


# ---------------------------------------------------------------------------
# The shape the contract freezes
# ---------------------------------------------------------------------------

@FIXTURES
def test_returns_exactly_the_contract_keys(root):
    assert list(agent.scan_repo(root)) == CONTRACT_KEYS


@FIXTURES
def test_repo_block(root):
    expected_languages = {"broken_shop": ["Python"], "clean_shop": ["HTML", "Python"],
                          "clean_shop_js": ["SQL", "TypeScript"]}[root.name]
    expected_files = {"broken_shop": 5, "clean_shop": 6, "clean_shop_js": 4}[root.name]

    repo = agent.scan_repo(root)["repo"]

    assert repo == {"path": str(root.resolve()), "commit_sha": None,
                    "languages": expected_languages, "files_scanned": expected_files}


def test_repo_path_is_absolute_even_when_given_a_relative_one(monkeypatch):
    monkeypatch.chdir(BROKEN_SHOP.parent)

    assert agent.scan_repo("broken_shop")["repo"]["path"] == str(BROKEN_SHOP.resolve())


@FIXTURES
def test_labels_stay_empty_when_the_llm_call_cannot_be_made(root):
    """No OPENAI_API_KEY under test (conftest.py). test_interpret.py covers the call itself."""
    state = agent.scan_repo(root)

    assert {finding["category"] for finding in state["personal_data_fields"]} <= {""}
    assert {finding["data_leaves_country"] for finding in state["third_party_sdks"]} <= {""}
    assert {hint["implication"] for hint in state["storage_hints"]} <= {""}


@FIXTURES
def test_searched_for_is_always_filled(root):
    assert agent.scan_repo(root)["consent_signals"]["searched_for"] == list(keywords.CONSENT_TERMS)


# ---------------------------------------------------------------------------
# Assembly: what the six tools return, and nothing else
# ---------------------------------------------------------------------------

@FIXTURES
def test_assembles_exactly_what_the_finders_return(root):
    expected = finders(collect.collect_files(root))

    state = agent.scan_repo(root)

    assembled = copy.deepcopy({key: state[key] for key in expected})
    for hint in assembled["storage_hints"]:   # regions is interpret.py's, resolved in Python, not the finder's (E6)
        assert "regions" in hint
        del hint["regions"]
    assert assembled == expected


@FIXTURES
def test_every_tool_reports_ok_on_a_fixture(root):
    status = agent.scan_repo(root)["scan_status"]

    assert status["skipped"] == []
    assert {status["tools"][tool] for tool in FINDER_TOOLS} == {"ok"}
    assert list(status["tools"]) == FINDER_TOOLS + ["interpret"]


def test_keeps_the_url_prefix_that_only_another_file_knows():
    """broken_shop's blueprint is registered under /api/v1 in app/__init__.py, not app/routes.py (E4)."""
    routes = [endpoint["route"] for endpoint in agent.scan_repo(BROKEN_SHOP)["collection_endpoints"]]

    assert routes == ["POST /api/v1/signup"]


def test_the_clean_fixtures_raise_no_false_alarms():
    """C5: anything clean_shop or clean_shop_js produces beyond EXPECTED.md is a failure."""
    clean = agent.scan_repo(CLEAN_SHOP)
    clean_js = agent.scan_repo(CLEAN_SHOP_JS)

    assert [(f["field"], f["source"], f["line"]) for f in clean["personal_data_fields"]] == [
        ("email", "models/user.py", 12)]
    assert [(s["package"], s["line"]) for s in clean["third_party_sdks"]] == [("google-cloud-storage", 5)]
    assert [e["route"] for e in clean["collection_endpoints"]] == ["POST /api/signup", "POST /api/account/email"]
    assert [(h["source"], h["line"]) for h in clean["storage_hints"]] == [
        (".env.example", 6), (".env.example", 7), (".env.example", 8)]
    assert clean["consent_signals"]["found"] is True
    assert len(clean["consent_signals"]["evidence"]) == 11

    assert clean_js["personal_data_fields"] == []
    assert clean_js["third_party_sdks"] == []
    assert clean_js["collection_endpoints"] == []
    assert clean_js["storage_hints"] == []
    assert clean_js["consent_signals"]["found"] is True


# ---------------------------------------------------------------------------
# The dispatcher
# ---------------------------------------------------------------------------

def test_dispatcher_success_shape():
    dispatched = agent.tool_dispatcher("collect_files", path=str(BROKEN_SHOP))

    assert dispatched["status"] == "success"  # the course notebook's "seccuss" is a typo
    assert dispatched["tool"] == "collect_files"
    assert sorted(dispatched["result"]) == [".env.example", "app/__init__.py", "app/routes.py",
                                            "models/user.py", "requirements.txt"]


def test_dispatcher_rejects_a_tool_it_does_not_have():
    assert agent.tool_dispatcher("find_national_ids") == {
        "status": "error", "tool": "find_national_ids", "error": 'Tool "find_national_ids" not found'}


def test_dispatcher_turns_a_raised_error_into_an_error_status():
    dispatched = agent.tool_dispatcher("collect_files", path=str(BROKEN_SHOP / "nowhere"))

    assert dispatched["status"] == "error"
    assert "nowhere" in dispatched["error"]


def test_every_registered_tool_is_in_the_fixed_order_and_keeps_its_own_name():
    assert list(agent.tool_registry) == list(agent.TOOL_ORDER)
    assert all(name == registered.name for name, registered in agent.tool_registry.items())
    assert all(registered.description for registered in agent.tool_registry.values())


@FIXTURES
def test_tools_return_the_contract_types_not_strings(root):
    files = collect.collect_files(root)

    assert isinstance(agent.find_consent_signals.run({"files": files}), dict)
    assert isinstance(agent.find_personal_data_fields.run({"files": files}), list)
    assert agent.find_storage_hints.run({"files": files}) == storage.find_storage_hints(files)


# ---------------------------------------------------------------------------
# A file that times out
# ---------------------------------------------------------------------------

def test_a_file_that_times_out_is_skipped_and_the_other_files_are_kept(monkeypatch, caplog):
    monkeypatch.setattr(agent, "FILE_TIME_BUDGET_SECONDS", 0.1)
    real = storage.find_storage_hints

    def slow(files):
        if ".env.example" in files:
            time.sleep(30)
        return real(files)

    monkeypatch.setattr(storage, "find_storage_hints", slow)
    with caplog.at_level(logging.WARNING):
        state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["storage_hints"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "storage_hints", "source": ".env.example",
         "reason": "timeout: still running after the 0.1s budget, so it was abandoned"}]
    # The hint on app/routes.py:15 is in another file, so it survives.
    assert [(hint["source"], hint["line"]) for hint in state["storage_hints"]] == [("app/routes.py", 15)]
    assert any(".env.example" in record.getMessage() for record in caplog.records)


def test_a_timeout_does_not_read_as_a_clean_repo(monkeypatch):
    """The whole point: no finding plus no skip means clean, no finding plus a skip does not."""
    monkeypatch.setattr(agent, "FILE_TIME_BUDGET_SECONDS", 0.1)
    monkeypatch.setattr(storage, "find_storage_hints", lambda files: time.sleep(30))

    state = agent.scan_repo(BROKEN_SHOP)

    assert state["storage_hints"] == []
    assert state["scan_status"]["tools"]["storage_hints"] == "failed"  # every file skipped, so nothing was read
    assert len(state["scan_status"]["skipped"]) == 5


# ---------------------------------------------------------------------------
# A file the finder cannot read
# ---------------------------------------------------------------------------

def test_one_file_that_raises_does_not_cost_the_tool_its_other_findings(monkeypatch):
    real = fields.find_personal_data_fields

    def breaks_on_the_model(files):
        if "models/user.py" in files:
            raise RecursionError("maximum recursion depth exceeded")
        return real(files)

    monkeypatch.setattr(fields, "find_personal_data_fields", breaks_on_the_model)
    state = agent.scan_repo(CLEAN_SHOP)

    assert state["scan_status"]["tools"]["personal_data_fields"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "personal_data_fields", "source": "models/user.py",
         "reason": "error: RecursionError: maximum recursion depth exceeded"}]
    assert state["personal_data_fields"] == []          # that file held the only field
    assert state["consent_signals"]["found"] is True    # and every other tool is untouched
    assert state["scan_status"]["tools"]["consent_signals"] == "ok"


def test_a_file_that_is_not_python_3_is_read_line_by_line_rather_than_skipped(tmp_path, caplog):
    """The finders already handle a parse error themselves (E5, Known limits), so the tool stays ok."""
    root = tmp_path / "shop"
    shutil.copytree(CLEAN_SHOP, root)
    (root / "legacy.py").write_text('print "consent recorded"\n', encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["consent_signals"] == "ok"
    assert state["scan_status"]["skipped"] == []
    assert any("can't be parsed as Python 3" in record.getMessage() for record in caplog.records)
    assert ("legacy.py", 1) in [(item["source"], item["line"]) for item in state["consent_signals"]["evidence"]]


def test_a_file_the_collector_cannot_read_leaves_the_scan_partial(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, root)
    write_bytes(root, "exports/customers.dat", b"name\x00email\x00national_id")

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collect_files"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "collect_files", "source": "exports/customers.dat",
         "reason": "unreadable: skipped, binary content that may hold data the scanner can't read"}]
    assert state["repo"]["files_scanned"] == 5  # the file the collector dropped is not one it scanned


def test_a_file_with_undecodable_bytes_is_kept_and_recorded(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, root)
    write_bytes(root, "models/legacy.py", b"# email = db.Column()\xff\n")

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collect_files"] == "partial"
    entry, = state["scan_status"]["skipped"]
    assert entry["tool"] == "collect_files"
    assert entry["source"] == "models/legacy.py"
    assert entry["reason"].startswith("undecodable: kept, but line 1 is not valid UTF-8")


# ---------------------------------------------------------------------------
# A tool that fails outright
# ---------------------------------------------------------------------------

def test_a_broken_tool_degrades_rather_than_crashing(monkeypatch):
    def broken(files):
        raise TypeError("'NoneType' object is not iterable")

    monkeypatch.setitem(agent.tool_registry, "find_third_party_sdks", broken)
    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["third_party_sdks"] == "failed"
    assert state["third_party_sdks"] == []
    # Every other tool still ran, so a failure costs one list rather than the scan.
    assert state["scan_status"]["tools"]["personal_data_fields"] == "ok"
    assert len(state["personal_data_fields"]) == 4
    assert list(state) == CONTRACT_KEYS


def test_a_tool_missing_from_the_registry_fails_rather_than_looking_clean(monkeypatch):
    monkeypatch.delitem(agent.tool_registry, "find_consent_signals")

    state = agent.scan_repo(CLEAN_SHOP)

    assert state["scan_status"]["tools"]["consent_signals"] == "failed"
    assert state["consent_signals"] == {"found": False, "evidence": [],
                                        "searched_for": list(keywords.CONSENT_TERMS)}


# ---------------------------------------------------------------------------
# The cross-file finders
# ---------------------------------------------------------------------------

def test_a_cross_file_failure_falls_back_to_reading_one_file_at_a_time(monkeypatch):
    real = endpoints.find_collection_endpoints

    def fails_on_the_whole_repo(files):
        if len(files) > 1:
            raise MemoryError("out of memory")
        return real(files)

    monkeypatch.setattr(endpoints, "find_collection_endpoints", fails_on_the_whole_repo)
    state = agent.scan_repo(BROKEN_SHOP)

    assert state["scan_status"]["tools"]["collection_endpoints"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "collection_endpoints", "source": None,
         "reason": "error: MemoryError: out of memory; reading the repo one file at a time instead, "
                   "without cross-file context"}]
    # The endpoint is still found, but without the url_prefix that lives in app/__init__.py.
    assert [endpoint["route"] for endpoint in state["collection_endpoints"]] == ["POST /signup"]


def test_the_consent_fallback_still_returns_the_consent_signals_dict(monkeypatch):
    real = consent.find_consent_signals

    def fails_on_the_whole_repo(files):
        if len(files) > 1:
            raise MemoryError("out of memory")
        return real(files)

    monkeypatch.setattr(consent, "find_consent_signals", fails_on_the_whole_repo)
    state = agent.scan_repo(CLEAN_SHOP)
    signals = state["consent_signals"]

    assert list(signals) == ["found", "evidence", "searched_for"]
    assert signals["found"] is True
    assert signals["searched_for"] == list(keywords.CONSENT_TERMS)
    assert [(item["source"], item["line"]) for item in signals["evidence"]] == [
        (".env.example", 8), ("app/routes.py", 11), ("app/routes.py", 29), ("app/routes.py", 30),
        ("app/routes.py", 33), ("app/routes.py", 44), ("app/templates/signup.html", 14),
        ("app/templates/signup.html", 15), ("app/templates/signup.html", 16),
        ("models/user.py", 18), ("models/user.py", 19)]


# ---------------------------------------------------------------------------
# A collector that fails
# ---------------------------------------------------------------------------

def test_a_missing_folder_returns_a_valid_empty_state(tmp_path):
    state = agent.scan_repo(tmp_path / "not-a-repo")

    assert list(state) == CONTRACT_KEYS
    assert state["repo"] == {"path": str(tmp_path / "not-a-repo"), "commit_sha": None,
                             "languages": [], "files_scanned": 0}
    assert state["personal_data_fields"] == state["third_party_sdks"] == []
    assert state["collection_endpoints"] == state["storage_hints"] == []
    assert state["unknowns"] == ["purpose_of_processing", "legal_basis", "retention_period", "consent_mechanism"]
    assert state["consent_signals"] == {"found": False, "evidence": [],
                                        "searched_for": list(keywords.CONSENT_TERMS)}


def test_a_failed_collector_says_the_finders_never_ran(tmp_path):
    status = agent.scan_repo(tmp_path / "not-a-repo")["scan_status"]

    # interpret is ok: with no finding there is nothing to label, so it makes no call and nothing can fail.
    assert status["tools"] == {"collect_files": "failed", "personal_data_fields": "not_run",
                               "third_party_sdks": "not_run", "collection_endpoints": "not_run",
                               "consent_signals": "not_run", "storage_hints": "not_run", "interpret": "ok"}
    entry, = status["skipped"]
    assert entry["tool"] == "collect_files" and entry["source"] is None
    assert "not-a-repo" in entry["reason"]


def test_a_file_where_a_folder_was_expected_returns_an_empty_state(tmp_path):
    path = tmp_path / "repo.zip"
    path.write_bytes(b"PK\x03\x04")

    state = agent.scan_repo(path)

    assert list(state) == CONTRACT_KEYS
    assert state["scan_status"]["tools"]["collect_files"] == "failed"


def test_a_collector_that_raises_something_unexpected_is_still_contract_shaped(monkeypatch):
    monkeypatch.setattr(collect, "collect_files", lambda path: 1 / 0)

    state = agent.scan_repo(BROKEN_SHOP)

    assert list(state) == CONTRACT_KEYS
    assert state["scan_status"]["tools"]["collect_files"] == "failed"
    assert state["scan_status"]["skipped"][0]["reason"] == "error: division by zero"


# ---------------------------------------------------------------------------
# The last gate: source and line (C2)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("finding", [
    pytest.param({"field": "email", "line": 3, "snippet": "", "category": "", "confidence": "high"}, id="no-source"),
    pytest.param({"field": "email", "source": "", "line": 3}, id="empty-source"),
    pytest.param({"field": "email", "source": "models/user.py"}, id="no-line"),
    pytest.param({"field": "email", "source": "models/user.py", "line": 0}, id="line-zero"),
    pytest.param({"field": "email", "source": "models/user.py", "line": "12"}, id="line-a-string"),
    pytest.param({"field": "email", "source": "models/user.py", "line": True}, id="line-a-bool"),
    pytest.param({"field": "email", "source": 12, "line": 3}, id="source-not-a-string"),
])
def test_a_finding_that_cannot_be_traced_is_dropped_and_logged(monkeypatch, caplog, finding):
    monkeypatch.setattr(fields, "find_personal_data_fields", lambda files: [dict(finding)])

    with caplog.at_level(logging.WARNING):
        state = agent.scan_repo(BROKEN_SHOP)

    assert state["personal_data_fields"] == []
    assert any("dropped a finding" in record.getMessage() for record in caplog.records)


def test_dropping_the_last_consent_line_takes_found_back_to_false(monkeypatch):
    monkeypatch.setattr(consent, "find_consent_signals", lambda files: {
        "found": True, "evidence": [{"signal": "consent", "source": "app.py", "kind": "other"}],
        "searched_for": list(keywords.CONSENT_TERMS)})

    signals = agent.scan_repo(CLEAN_SHOP)["consent_signals"]

    assert signals["evidence"] == []
    assert signals["found"] is False


def test_a_traceable_finding_is_kept(monkeypatch):
    finding = {"field": "national_id", "source": "models/user.py", "line": 12,
               "snippet": "national_id = db.Column(db.String(10))", "category": "", "confidence": "high"}
    monkeypatch.setattr(fields, "find_personal_data_fields", lambda files: [dict(finding)])

    assert agent.scan_repo(BROKEN_SHOP)["personal_data_fields"] == [finding] * 5


def test_a_windows_path_separator_is_warned_about_but_kept(monkeypatch, caplog):
    finding = {"field": "email", "source": "models\\user.py", "line": 10}
    monkeypatch.setattr(fields, "find_personal_data_fields", lambda files: [dict(finding)])

    with caplog.at_level(logging.WARNING):
        state = agent.scan_repo(CLEAN_SHOP)

    assert state["personal_data_fields"] == [finding] * 6
    assert any("forward slashes" in record.getMessage() for record in caplog.records)


# ---------------------------------------------------------------------------
# Nothing leaves the machine
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("variable", agent.TRACING_VARIABLES)
def test_langsmith_tracing_is_forced_off(variable):
    """C3 and C7: with tracing on, tool.run() POSTs the tool's arguments, which are the repo's source."""
    assert os.environ[variable] == "false"


def test_no_secret_from_a_fixture_reaches_the_state():
    """E8, checked on the assembled state rather than one finder at a time."""
    state = repr(agent.scan_repo(BROKEN_SHOP))

    for secret in ("AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI", "shop_admin", "CHANGE_ME"):
        assert secret not in state


# ---------------------------------------------------------------------------
# languages
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("service.go", ["Go"]),
    ("app.vue", ["Vue"]),
    ("main.tf", ["Terraform"]),
    ("Script.PY", ["Python"]),          # the extension is compared lower-case
    ("data.json", []),                  # data and configuration name no language
    ("notes.md", []),
    ("Dockerfile", []),
    ("legacy.h", []),                   # shared by two languages, so left out on purpose
])
def test_languages_come_from_the_collected_file_names(tmp_path, name, expected):
    (tmp_path / name).write_text("x = 1\n", encoding="utf-8")

    assert agent.scan_repo(tmp_path)["repo"]["languages"] == expected


def test_languages_are_sorted_and_have_no_repeats(tmp_path):
    """Eight languages, so a set that happens to iterate in sorted order can't pass by chance (1 order in 40,320).

    With three languages, an unsorted result matches sorted order for about 1 hash seed in 60, enough to let a missing
    sorted() through.
    """
    for name in ("h.vue", "g.ts", "f.tsx", "e.tf", "d.sql", "c.rs", "b.rb", "a.py", "z.py", "y.go"):
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")

    assert agent.scan_repo(tmp_path)["repo"]["languages"] == [
        "Go", "Python", "Ruby", "Rust", "SQL", "Terraform", "TypeScript", "Vue"]


def test_an_empty_folder_is_a_clean_scan_not_a_failed_one(tmp_path):
    state = agent.scan_repo(tmp_path)

    assert state["repo"] == {"path": str(tmp_path), "commit_sha": None, "languages": [], "files_scanned": 0}
    assert set(state["scan_status"]["tools"].values()) == {"ok"}
    assert state["scan_status"]["skipped"] == []


# ---------------------------------------------------------------------------
# The two ways a run can end without an answer at all
# ---------------------------------------------------------------------------

@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_finder_that_stops_without_returning_is_not_read_as_empty(monkeypatch):
    """A BaseException kills the worker thread silently, so no value and no error comes back."""
    def stops(files):
        raise SystemExit(1)

    monkeypatch.setattr(sdks, "find_third_party_sdks", stops)
    state = agent.scan_repo(BROKEN_SHOP)

    assert state["third_party_sdks"] == []
    assert state["scan_status"]["tools"]["third_party_sdks"] == "failed"
    assert {entry["reason"] for entry in state["scan_status"]["skipped"]} == {
        "error: the finder stopped without returning anything"}


def test_a_path_that_is_not_usable_at_all_still_returns_a_state():
    state = agent.scan_repo("shop\x00repo")

    assert list(state) == CONTRACT_KEYS
    assert state["scan_status"]["tools"]["collect_files"] == "failed"
    assert "ValueError" in state["scan_status"]["skipped"][0]["reason"]


# ---------------------------------------------------------------------------
# A routes file that imports nothing from Flask (the microblog app/api/tokens.py case)
# ---------------------------------------------------------------------------

def test_a_routes_file_without_a_flask_import_marks_collection_endpoints_partial(tmp_path, caplog):
    """A copy of broken_shop plus a file that imports only its blueprint, as microblog's app/api/tokens.py does.

    The WARNING alone would reach no one downstream, which is the failure scan_status exists to prevent. The checked-in
    fixtures stay warning-free (EXPECTED.md), so the case goes on a copy, not on broken_shop.
    """
    root = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, root)
    (root / "app" / "tokens.py").write_text(
        'from app.routes import bp\n\n\n@bp.route("/tokens", methods=["POST"])\ndef get_token():\n'
        '    return {"token": "issued"}\n',
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING):
        state = agent.scan_repo(root)

    assert [(record.path, record.line) for record in caplog.records
            if record.name == "scanner.endpoints" and record.levelno == logging.WARNING] == [("app/tokens.py", 4)]
    assert state["collection_endpoints"] == agent.scan_repo(BROKEN_SHOP)["collection_endpoints"]
    assert state["scan_status"]["tools"]["collection_endpoints"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "collection_endpoints", "source": "app/tokens.py",
         "reason": "unreadable: a route decorator on line 4 isn't read, because the file imports nothing from Flask"}]
    assert {key: value for key, value in state["scan_status"]["tools"].items()
            if key not in ("collection_endpoints", "interpret")} == {
        "collect_files": "ok", "personal_data_fields": "ok", "third_party_sdks": "ok", "consent_signals": "ok",
        "storage_hints": "ok"}


def test_every_route_decorator_in_one_unread_file_is_one_skipped_entry(tmp_path):
    """One entry per file, naming each line: a function route and a class route, as scan_status.skipped is per file."""
    root = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, root)
    write_bytes(root, "app/admin.py", (
        b'from app.routes import bp\n\n\n@bp.route("/admin/users", methods=["POST"])\ndef create_user():\n'
        b'    return "created"\n\n\n@bp.route("/admin/reports")\nclass Reports:\n    pass\n'
    ))

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collection_endpoints"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "collection_endpoints", "source": "app/admin.py",
         "reason": "unreadable: route decorators on lines 4, 9 aren't read, because the file imports nothing from Flask"}]


def test_a_file_without_flask_and_without_a_route_is_not_marked(tmp_path):
    """Not every file without Flask: only one where a route was actually found. app/tasks.py imports nothing from
    Flask and holds decorators, but none is a route, so nothing is recorded."""
    root = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, root)
    write_bytes(root, "app/tasks.py", (
        b'from app import celery, login\n\n\n@celery.task(bind=True)\ndef send(self):\n    return None\n\n\n'
        b'@login.user_loader\ndef load(user_id):\n    return user_id\n'
    ))

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collection_endpoints"] == "ok"
    assert state["scan_status"]["skipped"] == []


def test_routes_registered_by_add_resource_are_skipped_not_silently_absent(tmp_path):
    """The clinic repo's shape: Flask-RESTful resources registered with api.add_resource(), none of which the finder
    reads. The file is skipped, every line named, and the tool says partial, so the state never reads as a repo with no
    routes at all."""
    root = tmp_path / "clinic"
    write_bytes(root, "models.py", b'from flask_sqlalchemy import SQLAlchemy\n\ndb = SQLAlchemy()\n')
    write_bytes(root, "app.py", (
        b'from flask import Flask\nfrom flask_restful import Api, Resource\n\napp = Flask(__name__)\napi = Api(app)\n\n\n'
        b'class Patients(Resource):\n    def post(self):\n        return {}, 201\n\n\n'
        b'api.add_resource(Patients, "/api/patients/")\napi.add_resource(Patients, "/api/patients/<int:id>")\n'
    ))

    state = agent.scan_repo(root)

    assert state["collection_endpoints"] == []
    assert state["scan_status"]["tools"]["collection_endpoints"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "collection_endpoints", "source": "app.py",
         "reason": "unreadable: routes registered by add_resource() on lines 13, 14 aren't read"}]


def test_add_url_rule_in_a_file_that_is_read_is_skipped_too(tmp_path):
    """The file itself is read, but its route is not, so the route is recorded, not only logged."""
    root = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, root)
    write_bytes(root, "app/views.py", b'from flask import Flask\n\napp = Flask(__name__)\napp.add_url_rule("/signup", view_func=None)\n')

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collection_endpoints"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "collection_endpoints", "source": "app/views.py",
         "reason": "unreadable: a route registered by add_url_rule() on line 4 isn't read"}]


def test_a_class_based_view_in_a_flask_file_is_skipped(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, root)
    write_bytes(root, "app/resources.py", (
        b'from flask.views import MethodView\nfrom app.routes import bp\n\n\n@bp.route("/orders")\n'
        b'class Orders(MethodView):\n    def post(self):\n        return {}\n'
    ))

    state = agent.scan_repo(root)

    assert state["scan_status"]["tools"]["collection_endpoints"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "collection_endpoints", "source": "app/resources.py",
         "reason": "unreadable: a route decorator on a class on line 5 isn't read"}]


def test_a_route_whose_methods_are_not_a_literal_list_is_skipped(tmp_path, caplog):
    """The finder drops such a route whole, whatever its handler reads, so it is recorded like every other unread
    shape."""
    root = tmp_path / "shop"
    shutil.copytree(BROKEN_SHOP, root)
    write_bytes(root, "app/extra.py", (
        b'from flask import Blueprint\n\nbp = Blueprint("extra", __name__)\nMETHODS = ["POST"]\n\n\n'
        b'@bp.route("/extra", methods=METHODS)\ndef extra():\n    return ""\n'
    ))

    with caplog.at_level(logging.WARNING):
        state = agent.scan_repo(root)

    assert any("the route's methods aren't a literal list" in record.getMessage() for record in caplog.records)
    assert state["collection_endpoints"] == agent.scan_repo(BROKEN_SHOP)["collection_endpoints"]   # dropped whole
    assert state["scan_status"]["tools"]["collection_endpoints"] == "partial"
    assert state["scan_status"]["skipped"] == [
        {"tool": "collection_endpoints", "source": "app/extra.py",
         "reason": "unreadable: a route on line 7 isn't read, because its methods aren't a literal list"}]


# ---------------------------------------------------------------------------
# Tracing already on when scan_repo is called
# ---------------------------------------------------------------------------
#
# LangSmith reads its environment variables once per process and caches the answer, so the import-time guard only
# works if scanner.agent is imported before anything else in the process has used LangChain. These run in a fresh
# Python, because this test session imported scanner.agent long ago. LANGSMITH_ENDPOINT points at a closed local port,
# so even a failing test can't send anything off the machine.

TRACING_SCRIPT = """
import os, sys
sys.path.insert(0, {preflight!r})
if {read_first}:
    from langchain_core.tracers.context import _tracing_v2_is_enabled
    print(_tracing_v2_is_enabled())  # anything that uses LangChain first caches the answer for the process
else:
    print(os.environ["LANGSMITH_TRACING"] == "true")  # on in the environment, not yet read by anything
from scanner import agent
status = agent.scan_repo({repo!r})["scan_status"]
print(status["tools"]["collect_files"], status["tools"]["personal_data_fields"])
print(status["skipped"][0]["reason"] if status["skipped"] else "")
"""


PREFLIGHT = str(Path(agent.__file__).resolve().parent.parent)


def python_with_tracing_on(script: str) -> list[str]:
    """Run a script in a fresh Python whose environment turns LangSmith tracing on, and return its printed lines."""
    import subprocess
    import sys

    # This process's own guard set all four variables to false, and LangSmith reads the _V2 ones first, so they're
    # removed rather than inherited: otherwise tracing is never on in the child and every test here passes for nothing.
    env = {name: value for name, value in os.environ.items() if name not in agent.TRACING_VARIABLES}
    env.update(LANGSMITH_TRACING="true", LANGSMITH_ENDPOINT="http://127.0.0.1:9",
               LANGSMITH_API_KEY="lsv2_pt_placeholder_not_a_key", PYTHONIOENCODING="utf-8")
    run = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, encoding="utf-8",
                         timeout=120)
    assert run.returncode == 0, run.stderr
    return run.stdout.split("\n")


def scan_in_a_fresh_python(read_first: bool) -> list[str]:
    script = TRACING_SCRIPT.format(preflight=PREFLIGHT, read_first=read_first, repo=str(BROKEN_SHOP))
    return python_with_tracing_on(script)[:3]


def test_the_import_guard_turns_tracing_off_when_scanner_agent_is_imported_first():
    tracing_on_at_start, status, reason = scan_in_a_fresh_python(read_first=False)

    assert tracing_on_at_start == "True"
    assert (status, reason) == ("ok ok", "")


def test_a_scan_refuses_to_start_when_langchain_already_cached_tracing_on():
    tracing_on_at_start, status, reason = scan_in_a_fresh_python(read_first=True)

    assert tracing_on_at_start == "True"
    assert status == "failed not_run"
    assert reason.startswith("error: LangSmith tracing is on in this process")


def test_a_refused_scan_dispatches_no_tool_and_is_still_contract_shaped(monkeypatch):
    dispatched = []
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: True)
    monkeypatch.setattr(agent, "tool_dispatcher", lambda name, **kwargs: dispatched.append(name))

    state = agent.scan_repo(BROKEN_SHOP)

    assert dispatched == []
    assert list(state) == CONTRACT_KEYS
    assert state["repo"]["path"] == str(BROKEN_SHOP.resolve())
    assert state["scan_status"]["tools"] == {"collect_files": "failed", "personal_data_fields": "not_run",
                                             "third_party_sdks": "not_run", "collection_endpoints": "not_run",
                                             "consent_signals": "not_run", "storage_hints": "not_run",
                                             "interpret": "ok"}
    assert state["consent_signals"]["searched_for"] == list(keywords.CONSENT_TERMS)


@pytest.mark.parametrize("mode", [True, "local"])
def test_any_tracing_mode_counts_as_on(monkeypatch, mode):
    """LangSmith's tracing_is_enabled() can answer "local", which is truthy; refusing is the safe reading of it."""
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: mode)

    assert agent.scan_repo(BROKEN_SHOP)["scan_status"]["tools"]["collect_files"] == "failed"


# ---------------------------------------------------------------------------
# Every tool refuses to start while tracing is on, however it's called
# ---------------------------------------------------------------------------
#
# The dispatcher stays the course's, and the guard goes on the six tools, so it holds
# through the dispatcher, a direct call or a teammate's ReAct loop. It has to act before LangChain starts the run,
# because LangChain hands a run's arguments to its callbacks, the LangSmith tracer among them, at on_tool_start.

COURSE_DISPATCHER = """def tool_dispatcher(tool_name: str, **kwargs):
    \"\"\"Safe tool dispatcher with standardized response format.\"\"\"
    if tool_name not in tool_registry:
        return {'status': 'error', 'tool': tool_name, 'error': f'Tool "{tool_name}" not found'}
    try:
        tool = tool_registry[tool_name]
        result = tool.run(kwargs) if hasattr(tool, 'run') else tool(**kwargs)
        return {'status': 'success', 'tool': tool_name, 'result': result}
    except Exception as e:
        return {'status': 'error', 'tool': tool_name, 'error': str(e)}
"""

TOOL_INPUT = {"files": {".env.example": "AWS_REGION=eu-west-1\n"}}


class RunStarts(BaseCallbackHandler):
    """Records each tool run LangChain starts. The LangSmith tracer is a callback like this one, added in the same step."""

    def __init__(self):
        self.started = []

    def on_tool_start(self, serialized, input_str, **kwargs):
        self.started.append(input_str)


def test_the_dispatcher_is_still_the_course_s_own():
    """Word for word, with the one approved difference: success instead of the notebook's seccuss."""
    assert inspect.getsource(agent.tool_dispatcher) == COURSE_DISPATCHER


@pytest.mark.parametrize("name", agent.TOOL_ORDER)
def test_every_tool_refuses_before_langchain_starts_its_run(monkeypatch, name):
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: True)
    runs = RunStarts()
    arguments = {"path": str(BROKEN_SHOP)} if name == "collect_files" else TOOL_INPUT

    with pytest.raises(agent.TracingIsOn, match=f"LangSmith tracing is on in this process, so running {name} would"):
        agent.tool_registry[name].run(arguments, callbacks=[runs])

    assert runs.started == []  # a started run is one the tracer would have uploaded


@pytest.mark.parametrize("call", ["run", "arun", "invoke", "ainvoke", "batch", "stream"])
def test_a_tool_refuses_through_every_way_it_can_be_called(monkeypatch, call):
    """invoke and ainvoke are what a ReAct loop's tool node calls; batch and stream reach the same doors."""
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: True)
    guarded = agent.find_storage_hints
    calls = {
        "run": lambda: guarded.run(TOOL_INPUT),
        "arun": lambda: asyncio.run(guarded.arun(TOOL_INPUT)),
        "invoke": lambda: guarded.invoke(TOOL_INPUT),
        "ainvoke": lambda: asyncio.run(guarded.ainvoke(TOOL_INPUT)),
        "batch": lambda: guarded.batch([TOOL_INPUT]),
        "stream": lambda: list(guarded.stream(TOOL_INPUT)),
    }

    with pytest.raises(agent.TracingIsOn):
        calls[call]()


def test_through_the_dispatcher_a_refusal_is_an_error_status(monkeypatch):
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: True)

    dispatched = agent.tool_dispatcher("find_storage_hints", **TOOL_INPUT)

    assert dispatched["status"] == "error"
    assert dispatched["error"].startswith("LangSmith tracing is on in this process, so running find_storage_hints")


@pytest.mark.parametrize("name", agent.TOOL_ORDER)
def test_a_guarded_tool_is_the_tool_the_course_decorator_builds(name):
    """Same name, description and argument schema as a plain @tool, so a teammate's code sees no difference."""
    guarded, plain = agent.tool_registry[name], tool(agent.tool_registry[name].func)

    assert isinstance(guarded, StructuredTool)
    assert (guarded.name, guarded.description) == (plain.name, plain.description)
    assert guarded.args_schema.model_json_schema() == plain.args_schema.model_json_schema()


def test_a_direct_tool_call_refuses_when_langchain_already_cached_tracing_on():
    """The real case, unmocked: a teammate's process read tracing before importing scanner.agent, then calls a tool."""
    tracing_on_at_start, outcome, _ = python_with_tracing_on(f"""
import sys
sys.path.insert(0, {PREFLIGHT!r})
from langchain_core.tracers.context import _tracing_v2_is_enabled
print(_tracing_v2_is_enabled())
from scanner import agent
try:
    agent.find_storage_hints.invoke({{"files": {{".env.example": "AWS_REGION=eu-west-1"}}}})
    print("ran")
except agent.TracingIsOn:
    print("refused")
""")

    assert tracing_on_at_start == "True"
    assert outcome == "refused"


# ---------------------------------------------------------------------------
# Canary: the private langchain_core function the tracing guard depends on
# ---------------------------------------------------------------------------

def test_canary_langchain_core_still_decides_tracing_with_tracing_v2_is_enabled():
    """Fails loudly if a langchain_core upgrade removes, renames or stops using the function the guard relies on.

    Without this, an upgrade could leave the guard asking a question LangChain no longer uses to decide whether to
    trace, and every tool would run, uploading, while the guard reported tracing off. It was chosen over the public
    CallbackManager.configure() because that builds a LangSmith client when tracing is on, and the client contacts the
    server by itself.
    """
    import langchain_core
    from langchain_core.callbacks import manager
    from langchain_core.tracers import context

    version = f"langchain_core {langchain_core.__version__}"
    check = getattr(context, "_tracing_v2_is_enabled", None)
    assert callable(check), f"{version} no longer has tracers.context._tracing_v2_is_enabled: the tracing guard needs a new check"
    assert agent._tracing_v2_is_enabled is check, f"{version}: scanner.agent isn't using the check this canary tests"
    assert "_tracing_v2_is_enabled()" in inspect.getsource(manager._configure), (
        f"{version} no longer decides tracing with _tracing_v2_is_enabled(), so the guard may say off while runs upload")

    # Off in this process, whose first LangChain import came after scanner.agent's guard...
    assert not check()
    # ...on inside a tracing block, the way a teammate turns it on in code...
    token = context.tracing_v2_callback_var.set(object())
    try:
        assert check(), f"{version}: _tracing_v2_is_enabled() misses tracing turned on in code"
    finally:
        context.tracing_v2_callback_var.reset(token)
    # ...and on when the environment turned it on before anything else read it.
    turned_on_by_environment, = python_with_tracing_on(
        "from langchain_core.tracers.context import _tracing_v2_is_enabled\nprint(bool(_tracing_v2_is_enabled()))\n")[:1]
    assert turned_on_by_environment == "True", f"{version}: _tracing_v2_is_enabled() misses LANGSMITH_TRACING=true"
