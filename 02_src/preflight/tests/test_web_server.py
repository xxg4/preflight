"""web/server.py and run_web.py: the API over HTTP, the rules that keep it on this machine, and the boundary between
the web layer and the agents.

Nothing here opens a socket, clones over the network or calls a model: FastAPI's TestClient calls the app in process,
the checks run at once in the test's own thread, Agents 1 and 3 answer from a saved run, and the Judge's gate is
offline.
"""

import ast
import copy
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import run_report
import run_scan
import run_web
from judge_helpers import offline, slug  # noqa: F401 - offline is a fixture
from scanner.redact import redact
from web import jobs as checks
from web import wording as w
from helpers import BROKEN_SHOP
from web.server import create_app
from web_helpers import AGENT_3_KEYS, COMMIT, URL, given, saved, scanned, with_keys

PROJECT = Path(run_scan.__file__).resolve().parent
WEB = PROJECT / "web"
# Shaped like an OpenAI project key, and not one.
KEY = "sk-proj-Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4zAb7cDe0fGh3iJk6lMn"


@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setattr(checks, "problems", lambda: [])


@pytest.fixture
def app():
    made = create_app(checks.Jobs(background=lambda work: work()))
    yield made
    made.state.jobs.close()


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture
def run() -> dict:
    return saved()


@pytest.fixture
def agents(monkeypatch, run):
    """Agent 1 and Agent 3 from broken_shop's saved run; everything else as it is."""
    scans = []
    monkeypatch.setattr(run_scan, "scan_target", lambda url: scans.append(url) or scanned(run))
    monkeypatch.setattr(run_report, "researcher", lambda state: with_keys(state, run, AGENT_3_KEYS))
    return scans


# ---------------------------------------------------------------------------
# A check over HTTP
# ---------------------------------------------------------------------------

def test_a_whole_check_over_http(client, ready, agents, run, offline):
    offline()
    started = client.post("/api/scan", json={"url": f"  {URL}  "})
    assert started.status_code == 201
    job = started.json()
    assert agents == [URL]                                             # the link as run_scan checked it, trimmed
    assert (job["status"], job["stage"], job["repo"]["name"]) == ("awaiting_answers", w.INTERVIEWER, "broken_shop")
    assert [question["id"] for question in job["questions"]] == [question["id"] for question in run["questions"]]
    assert [step["key"] for step in job["steps"]] == list(w.STEPS)

    answered = client.post(f"/api/jobs/{job['id']}/answers", json={"answers": given(run)})
    assert answered.status_code == 202

    done = client.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "done" and done["report"]["verdict"] and done["error"] is None

    saved_state = client.get(f"/api/jobs/{job['id']}/state")
    assert saved_state.status_code == 200
    assert saved_state.headers["content-disposition"] == 'attachment; filename="broken_shop.preflight.json"'
    assert set(saved_state.json()) == set(run) and saved_state.json()["answers"] == run["answers"]


def test_answers_that_dont_fit_are_refused_naming_the_place_and_answers_are_taken_once(client, ready, agents, run,
                                                                                         offline):
    offline()
    job = client.post("/api/scan", json={"url": URL}).json()

    unfit = client.post(f"/api/jobs/{job['id']}/answers",
                        json={"answers": {"processing_basics": {"legal_basis": {"choice": "because we can"}}}})
    assert unfit.status_code == 400
    assert unfit.json()["error"] == {"kind": w.BAD_ANSWERS, "title": w.TITLES[w.BAD_ANSWERS], "retry": None,
                                     "message": "processing_basics.legal_basis: that choice isn't one of the options "
                                                "the part offered"}
    assert client.get(f"/api/jobs/{job['id']}").json()["status"] == "awaiting_answers"

    assert client.post(f"/api/jobs/{job['id']}/answers", json={"answers": given(run)}).status_code == 202
    again = client.post(f"/api/jobs/{job['id']}/answers", json={"answers": given(run)})
    assert again.status_code == 409 and again.json()["error"]["kind"] == w.NOT_WAITING
    assert client.post(f"/api/jobs/{job['id']}/retry").status_code == 409


def test_what_the_founder_types_is_recorded_redacted(client, ready, agents, run, offline):
    offline()
    job = client.post("/api/scan", json={"url": URL}).json()
    answers = copy.deepcopy(given(run))
    answers["processing_basics"]["purpose_of_processing"] = {"text": f"Accounts. Our key is {KEY}"}

    client.post(f"/api/jobs/{job['id']}/answers", json={"answers": answers})

    assert KEY not in client.get(f"/api/jobs/{job['id']}/state").text


def test_a_failure_past_the_answers_can_be_tried_again_over_http(client, ready, agents, run, offline, monkeypatch):
    offline(default=(500, {"error": {"message": "server error"}}))
    job = client.post("/api/scan", json={"url": URL}).json()
    client.post(f"/api/jobs/{job['id']}/answers", json={"answers": given(run)})
    failed = client.get(f"/api/jobs/{job['id']}").json()
    assert failed["status"] == "failed" and failed["error"]["retry"] == w.RESUME

    offline()
    assert client.post(f"/api/jobs/{job['id']}/retry").status_code == 202
    assert client.get(f"/api/jobs/{job['id']}").json()["status"] == "done"


@pytest.mark.parametrize("route, method", [("/api/jobs/{id}", "get"), ("/api/jobs/{id}/answers", "post"),
                                           ("/api/jobs/{id}/retry", "post"), ("/api/jobs/{id}/state", "get")])
def test_a_check_this_server_doesnt_hold_is_named_as_such(client, route, method):
    body = {"json": {"answers": {}}} if route.endswith("answers") else {}
    answered = getattr(client, method)(route.format(id="no-such-check"), **body)
    assert answered.status_code == 404 and answered.json()["error"]["kind"] == w.NO_SUCH_CHECK


def test_there_is_nothing_to_download_before_the_reader_has_written_anything(ready, monkeypatch):
    pending = []
    made = create_app(checks.Jobs(background=pending.append))
    try:
        job = TestClient(made, base_url="http://127.0.0.1").post("/api/scan", json={"url": URL}).json()
        early = TestClient(made, base_url="http://127.0.0.1").get(f"/api/jobs/{job['id']}/state")
    finally:
        made.state.jobs.close()
    assert job["status"] == "queued" and early.status_code == 409 and early.json()["error"]["message"] == w.NO_STATE_YET


# ---------------------------------------------------------------------------
# Links, and a server that can't run a check
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("link, reason", [
    ("http://github.com/o/r", "'http://github.com/o/r' isn't an https:// URL, so nothing was cloned."),
    ("git@github.com:o/r.git", "'git@github.com:o/r.git' isn't an https:// URL, so nothing was cloned."),
    ("https://github.com/o/r?tab=readme", "has a query or fragment, so nothing was cloned."),
    ("C:\\Users\\founder\\shop", "isn't an https:// URL, so nothing was cloned."),
    ("", "'' isn't an https:// URL, so nothing was cloned."),
])
def test_a_link_run_scan_would_refuse_is_refused_before_a_check_starts(client, ready, agents, link, reason):
    refused = client.post("/api/scan", json={"url": link})

    assert refused.status_code == 400 and agents == []
    error = refused.json()["error"]
    assert error["kind"] == w.BAD_LINK and reason in error["message"]
    assert error["message"].endswith("such as https://github.com/owner/repo.") and "run_scan.py" not in error["message"]


def test_a_link_carrying_credentials_is_refused_whole_and_never_shown(client, ready, agents):
    refused = client.post("/api/scan", json={"url": f"https://founder:{KEY}@github.com/o/r"})

    assert refused.status_code == 400 and agents == []
    assert "has an @" in refused.json()["error"]["message"] and KEY not in refused.text


def test_a_server_that_cant_run_a_check_says_why_before_anything_runs(client, agents):
    health = client.get("/api/health").json()
    assert health["ready"] is False and w.NO_KEY in health["problems"]     # conftest removes the key for every test

    refused = client.post("/api/scan", json={"url": URL})
    assert refused.status_code == 503 and agents == []
    assert refused.json()["error"]["kind"] == w.SERVER_SETUP and w.NO_KEY in refused.json()["error"]["message"]


# ---------------------------------------------------------------------------
# The developer switch: a folder on this machine, only when run_web.py is started with it
# ---------------------------------------------------------------------------

def test_with_the_switch_off_a_folder_is_refused_as_a_link_and_folders_go_unmentioned(client, ready, agents):
    refused = client.post("/api/scan", json={"url": str(BROKEN_SHOP)})

    assert refused.status_code == 400 and agents == []
    assert refused.json()["error"]["kind"] == w.BAD_LINK and "folder" not in refused.text.lower()
    assert client.get("/api/health").json()["folders"] is False


@pytest.fixture
def developer(ready, monkeypatch, run):
    """The switch on, with the scan recording what it was handed."""
    scanned_targets = []
    monkeypatch.setattr(run_scan, "scan_target", lambda target: scanned_targets.append(target) or scanned(run))
    made = create_app(checks.Jobs(background=lambda work: work(), allow_folders=True))
    yield TestClient(made, base_url="http://127.0.0.1:8000"), scanned_targets
    made.state.jobs.close()


def test_with_the_switch_on_a_folder_is_scanned_the_way_the_commands_scan_one(developer):
    client, scanned_targets = developer
    started = client.post("/api/scan", json={"url": f"  {BROKEN_SHOP}  "})

    assert started.status_code == 201 and scanned_targets == [str(BROKEN_SHOP)]
    assert started.json()["repo"] == {"source": "folder", "url": None, "name": "broken_shop", "commit": COMMIT,
                                      "upload": None}
    assert client.get("/api/health").json()["folders"] is True


def test_with_the_switch_on_a_path_that_is_no_folder_is_named_as_such_and_a_link_still_meets_run_scans_rules(
        developer, tmp_path):
    client, scanned_targets = developer
    missing = client.post("/api/scan", json={"url": str(tmp_path / "no-such-folder")})
    assert missing.status_code == 400 and missing.json()["error"]["message"] == w.NOT_A_FOLDER_MESSAGE

    refused = client.post("/api/scan", json={"url": "https://someone@github.com/o/r"})
    assert refused.status_code == 400 and "has an @" in refused.json()["error"]["message"]
    assert scanned_targets == []


def test_a_folder_scanned_from_the_web_is_never_removed(ready, tmp_path):
    """scan_target removes only the clones it made, and a folder is scanned in place (the user's decision)."""
    folder = tmp_path / "shop"
    folder.mkdir()
    (folder / "app.py").write_text("email = None\n", encoding="utf-8")
    jobs = checks.Jobs(background=lambda work: work(), allow_folders=True)
    try:
        job = jobs.start(str(folder))
    finally:
        jobs.close()

    assert (folder / "app.py").is_file() and job.state["repo"]["path"] == str(folder.resolve())


def test_run_web_turns_the_switch_on_only_when_asked(monkeypatch):
    made, routed = [], []
    monkeypatch.setattr(run_web.uvicorn, "run", lambda app, **options: made.append(app))
    monkeypatch.setattr(run_web.logging, "basicConfig", lambda **options: None)
    monkeypatch.setattr(run_web.run_scan, "fold_bundled_libraries", lambda: None)
    monkeypatch.setattr(run_web.run_report, "agent_3_in_the_log", lambda: routed.append(True))
    monkeypatch.setattr(checks, "problems", lambda: [])
    levels = {name: logging.getLogger(name).level for name in ("run_scan", "scanner")}
    try:
        run_web.main([])
        run_web.main(["--allow-folders"])
    finally:
        for name, level in levels.items():
            logging.getLogger(name).setLevel(level)
        for app in made:
            app.state.jobs.close()
    assert [app.state.jobs.allow_folders for app in made] == [False, True]
    assert routed == [True, True]                  # Agent 3's warnings go into the server's log


# ---------------------------------------------------------------------------
# This machine only
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("host, allowed", [("http://127.0.0.1:8000", True), ("http://localhost:8000", True),
                                           ("http://preflight.evil.example", False), ("http://192.168.1.20:8000", False)])
def test_a_request_must_name_this_machine_as_its_host(app, host, allowed):
    """A page elsewhere can point its own domain name at 127.0.0.1 and have the browser call it: the Host header still
    names that domain, so it is refused."""
    answered = TestClient(app, base_url=host).get("/api/health")
    assert (answered.status_code == 200) is allowed


@pytest.mark.parametrize("headers", [{"content-type": "text/plain"}, {}])
def test_a_body_that_doesnt_say_it_is_json_starts_nothing(client, ready, agents, headers):
    """A form or a fetch from another site can send text/plain, or no type at all, without asking first; FastAPI's
    strict content type reads neither as JSON, so no check starts and no credit is spent."""
    refused = client.post("/api/scan", content=json.dumps({"url": URL}), headers=headers)
    assert refused.status_code == 422 and agents == []


def test_no_other_site_may_call_the_api(client):
    asked = client.options("/api/scan", headers={"origin": "https://evil.example",
                                                 "access-control-request-method": "POST",
                                                 "access-control-request-headers": "content-type"})
    assert asked.status_code == 405 and "access-control-allow-origin" not in asked.headers


def test_there_is_no_api_browser(client):
    for route in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(route).status_code == 404


def test_run_web_listens_on_this_machine_only(monkeypatch):
    started = {}
    monkeypatch.setattr(run_web.uvicorn, "run", lambda app, **options: started.update(options))
    monkeypatch.setattr(run_web.logging, "basicConfig", lambda **options: None)
    monkeypatch.setattr(run_web.run_scan, "fold_bundled_libraries", lambda: None)
    monkeypatch.setattr(run_web.run_report, "agent_3_in_the_log", lambda: None)
    monkeypatch.setattr(checks, "problems", lambda: [])
    levels = {name: logging.getLogger(name).level for name in ("run_scan", "scanner")}
    try:
        assert run_web.main(["--port", "8123"]) == 0
        with pytest.raises(SystemExit):
            run_web.main(["--host", "0.0.0.0"])                    # there is no such option
    finally:
        for name, level in levels.items():
            logging.getLogger(name).setLevel(level)
    assert started == {"host": "127.0.0.1", "port": 8123, "access_log": False}


# ---------------------------------------------------------------------------
# The OpenAI key never leaves the server
# ---------------------------------------------------------------------------

def test_the_key_is_in_no_response_even_when_an_error_names_it(client, agents, run, offline, monkeypatch):
    """Every route, on success and on each kind of failure, with the key in the environment and in the words of the
    errors the agents raise. What the page reads is the server's own wording, or run_scan's masking of a message."""
    assert redact(KEY) != KEY                                           # the masking this rests on
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setattr(checks, "_agent_3_problems", lambda: [])
    monkeypatch.setattr(checks.shutil, "which", lambda name: "git")
    offline()
    said = []

    def keep(response):
        said.append(response.text)
        return response.json()

    job = keep(client.post("/api/scan", json={"url": URL}))
    keep(client.post(f"/api/jobs/{job['id']}/answers", json={"answers": given(run)}))
    keep(client.get(f"/api/jobs/{job['id']}"))
    keep(client.get(f"/api/jobs/{job['id']}/state"))
    keep(client.get("/api/health"))

    def clone_fails(url):
        raise run_scan.CloneFailed(f"couldn't clone {url}: fatal: Incorrect API key provided: {KEY}")
    monkeypatch.setattr(run_scan, "scan_target", clone_fails)
    failed = keep(client.post("/api/scan", json={"url": URL}))
    keep(client.get(f"/api/jobs/{failed['id']}"))

    from rag.embeddings import ModelUnavailable

    def agent_3_fails(state):
        try:
            raise ModelUnavailable(f"refused: {KEY}")
        except ModelUnavailable as error:
            raise run_report.StageFailed(f"Agent 3 could not run (ModelUnavailable: refused: {KEY})") from error
    monkeypatch.setattr(run_scan, "scan_target", lambda url: scanned(run))
    monkeypatch.setattr(run_report, "researcher", agent_3_fails)
    third = keep(client.post("/api/scan", json={"url": URL}))
    keep(client.post(f"/api/jobs/{third['id']}/answers", json={"answers": given(run)}))
    assert keep(client.get(f"/api/jobs/{third['id']}"))["error"]["kind"] == w.SERVER_SETUP

    assert len(said) == 10 and not [text for text in said if KEY in text]


# ---------------------------------------------------------------------------
# The web layer reaches the pipeline only through its entry points, and the agents never reach the web layer
# ---------------------------------------------------------------------------

NETWORK_PROCESS_AND_MODEL = {"subprocess", "socket", "ssl", "urllib", "http", "httpx", "requests", "ftplib",
                             "smtplib", "xmlrpc", "multiprocessing", "webbrowser", "pty", "git", "pygit2", "dulwich",
                             "openai", "langchain_core", "langsmith", "numpy", "faiss", "jsonschema"}
WEB_PACKAGES = {"fastapi", "starlette", "uvicorn", "pydantic", "web"}


def imports(path: Path, top_level_only: bool = False) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for module in [path] if path.is_file() else sorted(path.glob("*.py")):
        tree = ast.parse(module.read_text(encoding="utf-8"))
        for node in (tree.body if top_level_only else ast.walk(tree)):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                found.setdefault(name.split(".")[0], set()).add(module.name)
    return found


def test_the_web_layer_has_no_git_network_or_model_code_of_its_own():
    """No second code path: git and the network are run_scan's, the models are the agents', and Agent 3's stack is
    imported only inside the two functions that need it, as run_report does (C4')."""
    for place in (WEB, PROJECT / "run_web.py"):
        found = imports(place)
        assert {name: files for name, files in found.items() if name in NETWORK_PROCESS_AND_MODEL} == {}
    assert "rag" not in imports(WEB, top_level_only=True)
    assert imports(WEB)["rag"] == {"jobs.py"}
    assert {"run_scan", "run_report", "clarify", "judge", "advise"} <= set(imports(WEB))


def test_fastapi_and_uvicorn_stay_in_the_web_layer():
    found = imports(WEB)
    assert found["fastapi"] == found["starlette"] == found["pydantic"] == {"server.py"}
    assert "uvicorn" not in found and imports(PROJECT / "run_web.py")["uvicorn"] == {"run_web.py"}


@pytest.mark.parametrize("package", ["scanner", "clarify", "judge", "advise"])
def test_no_agent_imports_the_web_layer_or_its_packages(package):
    """The scanning pipeline keeps C4's four packages and Agent 4 C4''s seven: the web's two are the web's alone."""
    found = imports(PROJECT / package)
    assert {name: files for name, files in found.items() if name in WEB_PACKAGES} == {}


def test_every_web_module_imports_run_scan_first_so_tracing_is_off_before_langchain_loads():
    for module in [*sorted(WEB.glob("*.py")), PROJECT / "run_web.py"]:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        project = [node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
                   and _name(node) in {"run_scan", "run_report", "clarify", "judge", "advise", "scanner", "web"}]
        if project:
            assert _name(project[0]) in {"run_scan", "run_report", "web"}, module.name


def _name(node) -> str:
    return (node.names[0].name if isinstance(node, ast.Import) else node.module).split(".")[0]


def test_a_report_with_a_point_not_judged_can_be_judged_again_over_http(client, ready, agents, run, offline):
    """The same /retry a failed check takes: a complete report comes back, and no question is asked."""
    first = run["legal_points"][0]["finding_ref"]
    offline(**{slug(first): (500, {"error": {"message": "server error"}})})
    job = client.post("/api/scan", json={"url": URL}).json()
    client.post(f"/api/jobs/{job['id']}/answers", json={"answers": given(run)})
    assert client.get(f"/api/jobs/{job['id']}").json()["report"]["not_judged"]["points"] == [first]

    offline()
    assert client.post(f"/api/jobs/{job['id']}/retry").status_code == 202
    finished = client.get(f"/api/jobs/{job['id']}").json()
    assert finished["status"] == "done" and finished["report"]["not_judged"] is None and finished["questions"] is None
