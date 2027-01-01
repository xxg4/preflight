"""run_scan.py: the hand-run entry point that clones a public repo when given a URL, and prints a scan for a person to read.

It adds nothing to the pipeline, so these tests hold it to four things. It runs scan_repo once and labels nothing
itself (C1). Its summary shows what the state holds, including what wasn't labelled and what wasn't read, so a partial
scan can't read as a clean one. Its output survives a stream that isn't UTF-8. And a URL is cloned only under the user's security rules, with the network code kept out of the
scanning pipeline (C7).

No test calls OpenAI: conftest.py removes the key, and the child processes here don't inherit one. No test reaches the
network either: git is replaced for every test here, and the one test that runs the real git clones a local repo.
"""

import ast
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

import run_scan
from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS
from scanner import agent, interpret, keywords

FIXTURES = pytest.mark.parametrize("root", [BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS],
                                   ids=["broken_shop", "clean_shop", "clean_shop_js"])

RUN_SCAN = Path(run_scan.__file__).resolve()
IMPLICATION = "The data is held outside Saudi Arabia."

URL = "https://github.com/miguelgrinberg/microblog"
COMMIT = "a975ef64864354867c88e0ed3a17ba7d17dca752"
GIT = "C:/Program Files/Git/cmd/git.exe"
TOKEN = "ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"  # shaped like a GitHub token, and not one


@pytest.fixture(autouse=True)
def no_git(monkeypatch):
    """git fails any test here that doesn't replace it on purpose, so no test clones anything over the network."""
    monkeypatch.setattr(run_scan, "_run", lambda command, **options: pytest.fail(f"git was run: {command}"))


class FakeGit:
    """Stands in for git: records each command, clones by making the folder, and answers rev-parse with a commit."""

    def __init__(self):
        self.calls, self.clone, self.commit = [], None, COMMIT + "\n"

    def __call__(self, command, **options):
        self.calls.append((command, options))
        if "clone" not in command:
            return subprocess.CompletedProcess(command, 0, self.commit, "")
        if self.clone:
            return self.clone(command, options)
        Path(command[-1]).mkdir()
        return subprocess.CompletedProcess(command, 0, "", f"Cloning into '{command[-1]}'...\n")


@pytest.fixture
def git(monkeypatch, tmp_path):
    """A fake git, with the system's temp folder moved to tmp_path so every clone's folder can be seen."""
    fake = FakeGit()
    monkeypatch.setattr(run_scan, "_run", fake)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(run_scan.shutil, "which", lambda name: GIT if name == "git" else None)
    return fake


def labelled(root: Path) -> dict:
    """A fixture's scan with every label set, as a reply that passed interpret.py's checks would leave it."""
    state = agent.scan_repo(root)
    for field in state["personal_data_fields"]:
        field["category"] = "identifier"
    for sdk in state["third_party_sdks"]:
        sdk["data_leaves_country"] = "likely"
    for hint in state["storage_hints"]:
        hint["implication"] = IMPLICATION
    state["scan_status"]["tools"]["interpret"] = "ok"
    return state


def section(text: str, title: str) -> list[str]:
    """The lines of the summary's section that starts with title. Sections are separated by a blank line."""
    [lines] = [block.split("\n") for block in text.split("\n\n") if block.startswith(title)]
    return lines


def cells(lines: list[str]) -> list[list[str]]:
    """A table's rows, split into cells: columns are at least two spaces apart, and no value here holds two spaces."""
    return [re.split(r" {2,}", line.strip()) for line in lines]


def table(header: list[str], rows: list[list[str]]) -> list[list[str]]:
    return [header, *rows] if rows else [["none found"]]


def where(item: dict) -> str:
    return f"{item['source']}:{item['line']}"


def run_cli(*args: str, **env: str) -> tuple[int, str, str]:
    """run_scan.py in a fresh Python, as a person runs it, with no OpenAI key in its environment."""
    environment = {name: value for name, value in os.environ.items() if name != "OPENAI_API_KEY"} | env
    run = subprocess.run([sys.executable, str(RUN_SCAN), *args], env=environment, capture_output=True, timeout=120)
    return (run.returncode, *(stream.decode("utf-8").replace("\r\n", "\n") for stream in (run.stdout, run.stderr)))


# ---------------------------------------------------------------------------
# The summary shows what the state holds
# ---------------------------------------------------------------------------

@FIXTURES
def test_the_summary_shows_every_finding_with_its_labels_and_where_it_was_found(root):
    state = labelled(root)
    text = run_scan.summary(state)
    repo = state["repo"]

    assert text.split("\n")[0] == (f"Repo: {repo['path']}, {repo['files_scanned']} files scanned, "
                                   f"languages: {', '.join(repo['languages'])}")
    assert cells(section(text, "Personal data fields")[1:]) == table(
        ["field", "category", "confidence", "where"],
        [[field["field"], "identifier", field["confidence"], where(field)] for field in state["personal_data_fields"]])
    assert cells(section(text, "Third-party SDKs")[1:]) == table(
        ["package", "purpose", "data leaves the country", "where"],
        [[sdk["package"], sdk["purpose_guess"], "likely (model's guess, not evidence)", where(sdk)]
         for sdk in state["third_party_sdks"]])
    assert cells(section(text, "Collection endpoints")[1:]) == table(
        ["route", "auth required", "where", "fields accepted"],
        [[endpoint["route"], "yes" if endpoint["auth_required"] else "no", where(endpoint),
          ", ".join(endpoint["fields_accepted"]) or "none found"] for endpoint in state["collection_endpoints"]])
    assert section(text, "Storage hints")[1:] == (
        [line for hint in state["storage_hints"] for line in (f"  {where(hint)}  {hint['signal']}", f"    {IMPLICATION}")]
        or ["  none found"])


def test_data_leaves_country_is_marked_as_the_models_guess_because_label_basis_says_so():
    state = labelled(BROKEN_SHOP)
    assert state["label_basis"] == {"third_party_sdks.data_leaves_country": "model_judgment"}
    marked = section(run_scan.summary(state), "Third-party SDKs")[2:]
    assert len(marked) == 2 and all("likely (model's guess, not evidence)" in row for row in marked)

    state["label_basis"] = {"third_party_sdks.data_leaves_country": "scan_evidence"}
    unmarked = section(run_scan.summary(state), "Third-party SDKs")[2:]
    assert len(unmarked) == 2 and all("likely" in row and "guess" not in row for row in unmarked)


def test_labels_a_failed_labelling_left_empty_read_as_not_labelled():
    state = agent.scan_repo(BROKEN_SHOP)  # no key under test, so the labelling fails
    assert state["scan_status"]["tools"]["interpret"] == "failed"
    text = run_scan.summary(state)

    assert [row[1] for row in cells(section(text, "Personal data fields")[2:])] == ["(not labelled)"] * 4
    assert [row[2] for row in cells(section(text, "Third-party SDKs")[2:])] == ["(not labelled)"] * 2
    assert section(text, "Storage hints")[2::2] == ["    (not labelled)"] * 4
    assert ["interpret", "failed: labelling failed, so every label is empty; the log says why"] in cells(
        section(text, "Scan status"))


def test_a_list_nothing_was_found_in_says_none_found():
    text = run_scan.summary(agent.scan_repo(CLEAN_SHOP_JS))

    for title in ("Personal data fields", "Third-party SDKs", "Collection endpoints", "Storage hints"):
        assert section(text, title) == [f"{title}: 0", "  none found"]


@pytest.mark.parametrize("status, meaning", [
    ("partial", "some files weren't fully read"),
    ("failed", "nothing was read"),
    ("not_run", "it never ran"),
])
def test_a_list_from_a_tool_that_didnt_read_everything_doesnt_read_as_clean(status, meaning):
    state = agent.scan_repo(CLEAN_SHOP_JS)
    for key in ("personal_data_fields", "consent_signals"):
        state["scan_status"]["tools"][key] = status
    text = run_scan.summary(state)

    note = f" (tool {status}: {meaning}, so this may be incomplete)"
    assert section(text, "Personal data fields") == [f"Personal data fields: 0{note}", "  none found"]
    assert section(text, "Consent")[0] == f"Consent: found, 6 lines{note}"
    assert ["personal_data_fields", f"{status}: {meaning}"] in cells(section(text, "Scan status"))


def test_consent_evidence_is_listed_under_its_kind_and_every_kind_is_named():
    state = agent.scan_repo(CLEAN_SHOP)
    evidence = state["consent_signals"]["evidence"]
    consent = section(run_scan.summary(state), "Consent")

    assert consent[0] == f"Consent: found, {len(evidence)} lines"
    assert [line for line in consent[1:] if not line.startswith("    ")] == [
        "  ui_prompt (they asked): 3",
        "  server_check (they enforced it): 2",
        "  storage (they can prove it): 5",
        "  policy_doc (a notice exists): 1",
        "  other (a term matched, and nothing more is known): none found",
    ]
    listed, kind = {}, None
    for line in consent[1:]:
        if line.startswith("    "):
            listed[line.strip()] = kind
        else:
            kind = line.split()[0]
    assert listed == {f"{where(item)}  {item['signal']}": item["kind"] for item in evidence}


def test_when_no_consent_is_found_the_summary_says_what_was_searched_for():
    consent = section(run_scan.summary(agent.scan_repo(BROKEN_SHOP)), "Consent")

    assert consent == ["Consent: not found", f"  searched for: {', '.join(keywords.CONSENT_TERMS)}"]


def test_every_unknowns_topic_is_shown_in_plain_language():
    assert list(run_scan.UNKNOWNS) == [*interpret.ALWAYS_UNKNOWN, "consent_mechanism"]
    unknowns = section(run_scan.summary(agent.scan_repo(BROKEN_SHOP)), "Unknowns")

    assert unknowns == [
        "Unknowns: 4, for Agent 2 to ask the founder",
        "  purpose_of_processing  why the app processes personal data",
        "  legal_basis            the legal basis for processing it",
        "  retention_period       how long personal data is kept",
        "  consent_mechanism      how consent is asked for, checked and recorded",
    ]


@FIXTURES
def test_the_scan_status_names_every_tool_and_its_status(root):
    state = labelled(root)

    assert cells(section(run_scan.summary(state), "Scan status")) == [
        ["Scan status"], *([tool, "ok"] for tool in state["scan_status"]["tools"]), ["skipped: none"]]


def test_skipped_files_are_listed_with_their_tool_and_reason():
    state = agent.scan_repo(BROKEN_SHOP)
    state["scan_status"]["skipped"] = [
        {"tool": "collection_endpoints", "source": "app/api/tokens.py",
         "reason": "unreadable: route decorators on lines 6, 14 aren't read, because the file imports nothing from Flask"},
        {"tool": "consent_signals", "source": None, "reason": "timeout: the whole-repo read ran out of time"},
    ]

    assert cells(section(run_scan.summary(state), "Scan status")[-3:]) == [
        ["skipped: 2"],
        ["collection_endpoints", "app/api/tokens.py",
         "unreadable: route decorators on lines 6, 14 aren't read, because the file imports nothing from Flask"],
        ["consent_signals", "(no single file)", "timeout: the whole-repo read ran out of time"],
    ]


# ---------------------------------------------------------------------------
# main: one scan, no second labelling, local folders only
# ---------------------------------------------------------------------------

def test_main_scans_once_and_labels_only_through_scan_repo(monkeypatch, capsys):
    scans, labels = [], []
    scan_repo, label = agent.scan_repo, interpret.label
    monkeypatch.setattr(agent, "scan_repo", lambda path: scans.append(path) or scan_repo(path))
    monkeypatch.setattr(interpret, "label", lambda state, files: labels.append(state) or label(state, files))

    assert run_scan.main([str(BROKEN_SHOP)]) == 0
    assert scans == [BROKEN_SHOP] and len(labels) == 1
    assert capsys.readouterr().out == run_scan.summary(scan_repo(BROKEN_SHOP)) + "\n"


def test_json_prints_exactly_the_state_scan_repo_returns(capsys):
    assert run_scan.main([str(CLEAN_SHOP), "--json"]) == 0

    assert json.loads(capsys.readouterr().out) == agent.scan_repo(CLEAN_SHOP)


@pytest.mark.parametrize("target", ["missing", "a_file.py", "github.com/miguelgrinberg/microblog"])
def test_a_path_that_isnt_a_local_folder_is_refused_before_anything_is_scanned(target, tmp_path, monkeypatch, capsys):
    (tmp_path / "a_file.py").write_text("email = None\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(agent, "scan_repo", lambda path: pytest.fail(f"{path} was scanned"))

    with pytest.raises(SystemExit) as refused:
        run_scan.main([target])
    assert refused.value.code == 2
    assert f"{target} isn't a local folder or an https:// URL" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# As a person runs it: a fresh Python, on a stream that isn't UTF-8
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("flag", [[], ["--json"]], ids=["summary", "json"])
def test_the_output_survives_a_stream_that_isnt_utf8_and_keeps_arabic_readable(flag):
    code, out, err = run_cli(str(BROKEN_SHOP), *flag, PYTHONIOENCODING="cp1252")

    assert code == 0, err
    assert all(term in out for term in keywords.CONSENT_TERMS)  # the Arabic written as itself, not escaped
    if flag:
        assert json.loads(out) == agent.scan_repo(BROKEN_SHOP)
    else:
        assert out == run_scan.summary(agent.scan_repo(BROKEN_SHOP)) + "\n"


def test_the_log_goes_to_stderr_with_the_scanners_info_lines():
    code, out, err = run_cli(str(CLEAN_SHOP_JS), PYTHONIOENCODING="utf-8")

    assert code == 0
    assert err == "INFO scanner.interpret: nothing to label: no personal data fields, SDKs or storage hints, so OpenAI wasn't called\n"
    assert out == run_scan.summary(agent.scan_repo(CLEAN_SHOP_JS)) + "\n"


# ---------------------------------------------------------------------------
# A URL: cloned under the user's security rules, then scanned like any folder
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("argument, remote", [
    (URL, True), ("HTTPS://github.com/o/r", True), ("http://github.com/o/r", True), ("ssh://git@github.com/o/r", True),
    ("git://github.com/o/r", True), ("file:///C:/repo", True), ("ext::sh -c touch% pwned", True), ("fd::17", True),
    ("git@github.com:o/r.git", True), ("github.com:o/r", True), ("https:github.com/o/r", True),
    ("C:\\Users\\me\\repo", False), ("C:/Users/me/repo", False), ("preflight/test_repos/broken_shop", False),
    ("repo", False), ("./x:y", False), ("\\\\server\\share\\repo", False), ("~/repo", False),
    ("github.com/o/r", False),
])
def test_what_git_would_read_as_a_remote_is_treated_as_a_url(argument, remote):
    assert run_scan.looks_like_url(argument) is remote


NOT_HTTPS = "isn't an https:// URL, so nothing was cloned"
CREDENTIALS = "use your system's git credential manager instead"
UNPRINTABLE = "holds spaces, control characters or non-ASCII text"


@pytest.mark.parametrize("url, reason", [
    ("ext::sh -c touch% pwned", NOT_HTTPS),
    ("file:///C:/Users/me/repo", NOT_HTTPS),
    ("git://github.com/o/r", NOT_HTTPS),
    ("ssh://git@github.com/o/r.git", NOT_HTTPS),
    ("git@github.com:o/r.git", NOT_HTTPS),
    ("http://github.com/o/r", NOT_HTTPS),
    (f"https://user:{TOKEN}@github.com/o/r", CREDENTIALS),
    (f"https://{TOKEN}@github.com/o/r", CREDENTIALS),
    ("https://@github.com/o/r", CREDENTIALS),
    ("https://github.com/o/r?access_token=abc", "has a query or fragment"),
    ("https://github.com/o/r#readme", "has a query or fragment"),
    ("https://github.com/o/my repo", UNPRINTABLE),
    ("https://github.com/o/r\n--upload-pack=touch", UNPRINTABLE),
    ("https://github.com/o/r\u00e9", UNPRINTABLE),
    ("https:///o/r", "names no host"),
])
def test_only_a_public_https_url_is_cloned(url, reason, git, tmp_path):
    with pytest.raises(run_scan.UnsafeUrl, match=re.escape(reason)):
        run_scan.clone_repo(url)

    assert git.calls == [] and list(tmp_path.iterdir()) == []


def test_an_accepted_url_goes_to_git_as_written_with_its_scheme_in_lower_case():
    assert run_scan.check_url(URL) == URL
    assert run_scan.check_url("HTTPS://github.com/o/r.git") == "https://github.com/o/r.git"


def test_a_clone_is_shallow_https_only_promptless_and_lands_in_a_fresh_temp_folder(git, tmp_path):
    folder, commit = run_scan.clone_repo(URL)

    assert (folder.name, commit) == ("microblog", COMMIT) and folder.is_dir()
    assert folder.parent.parent == tmp_path and folder.parent.name.startswith("preflight_clone_")
    assert not folder.is_relative_to(Path.cwd())
    [(clone, clone_options), (head, head_options)] = git.calls
    assert clone == [GIT, "-c", "credential.helper=", "-c", "core.longpaths=true", "clone", "--depth", "1",
                     "--no-recurse-submodules", "--", URL, str(folder)]
    assert head == [GIT, "-C", str(folder), "rev-parse", "HEAD"]
    assert (clone_options["timeout"], head_options["timeout"]) == (300, 30)
    for options in (clone_options, head_options):
        assert options["cwd"] == folder.parent
        assert {name: options["env"][name] for name in run_scan.GIT_ENVIRONMENT} == {
            "GIT_ALLOW_PROTOCOL": "https", "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": "",
            "GCM_INTERACTIVE": "never", "GIT_LFS_SKIP_SMUDGE": "1",
        }


@pytest.mark.parametrize("text, masked", [
    (f"https://user:{TOKEN}@github.com/o/r", "https://[REDACTED]@github.com/o/r"),
    ("https://bob:p/ss@github.com/o/r.git", "https://[REDACTED]@github.com/o/r.git"),
    (f"fatal: unable to access 'https://x-access-token:{TOKEN}@github.com/o/r/': The requested URL returned error: 403",
     "fatal: unable to access 'https://[REDACTED]@github.com/o/r/': The requested URL returned error: 403"),
    ("https://github.com/o/r?t=abc123", "https://github.com/o/r?[REDACTED]"),
    (f"ext::sh -c echo {TOKEN}", "ext::sh -c echo [REDACTED]"),
    (URL, URL),
    (COMMIT, COMMIT),
])
def test_what_is_logged_or_shown_has_every_credential_shaped_part_masked(text, masked):
    assert run_scan.shown(text) == masked


@pytest.mark.parametrize("url", [f"https://user:{TOKEN}@github.com/o/r", f"http://{TOKEN}@github.com/o/r",
                                 "https://bob:p/ss@github.com/o/r"])
def test_a_refused_url_is_named_without_its_credentials(url, git, capsys, caplog):
    caplog.set_level(logging.DEBUG)

    with pytest.raises(SystemExit) as refused:
        run_scan.main([url])
    assert refused.value.code == 2 and git.calls == []
    output = capsys.readouterr().err + caplog.text
    assert "[REDACTED]@github.com/o/r" in output
    assert TOKEN not in output and "p/ss" not in output and "bob" not in output and "user:" not in output


def test_the_log_masks_credentials_even_when_the_url_check_lets_them_through(git, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="run_scan")
    monkeypatch.setattr(run_scan, "check_url", lambda url: url)  # as if the first guard had failed

    folder, _ = run_scan.clone_repo(f"https://user:{TOKEN}@github.com/o/r")

    assert TOKEN not in caplog.text
    assert [record.getMessage() for record in caplog.records] == [
        "cloning https://[REDACTED]@github.com/o/r, shallow, with up to 300 s to finish",
        f"cloned https://[REDACTED]@github.com/o/r at commit {COMMIT} into {folder}",
    ]


def test_a_failed_clone_says_why_with_credentials_masked_and_leaves_no_folder(git, tmp_path):
    # A url.insteadOf rule in someone's git config can put a token back into the URL git reports.
    git.clone = lambda command, options: subprocess.CompletedProcess(command, 128, "", (
        f"Cloning into '{command[-1]}'...\n"
        f"fatal: unable to access 'https://x-access-token:{TOKEN}@github.com/o/r/': The requested URL returned error: 403\n"))

    with pytest.raises(run_scan.CloneFailed) as failed:
        run_scan.clone_repo("https://github.com/o/r")
    assert str(failed.value) == ("couldn't clone https://github.com/o/r: fatal: unable to access "
                                 "'https://[REDACTED]@github.com/o/r/': The requested URL returned error: 403")
    assert list(tmp_path.iterdir()) == []


def test_a_private_or_missing_repo_is_told_run_scan_clones_public_repos_only(git, tmp_path):
    git.clone = lambda command, options: subprocess.CompletedProcess(command, 128, "", (
        "Cloning into 'r'...\nfatal: could not read Username for 'https://github.com': terminal prompts disabled\n"))

    with pytest.raises(run_scan.CloneFailed) as failed:
        run_scan.clone_repo("https://github.com/o/r")
    assert str(failed.value) == (
        "couldn't clone https://github.com/o/r: fatal: could not read Username for 'https://github.com': terminal prompts "
        "disabled. The repo may be private or may not exist: run_scan.py clones public repos only, so check the URL, or "
        "clone a private repo yourself with git and pass its folder")
    assert list(tmp_path.iterdir()) == []


def test_a_clone_past_its_timeout_fails_and_leaves_no_folder(git, tmp_path):
    def stalls(command, options):
        packs = Path(command[-1], ".git", "objects", "pack")
        packs.mkdir(parents=True)
        (packs / "pack-0.pack").write_bytes(b"PACK")
        os.chmod(packs / "pack-0.pack", stat.S_IREAD)  # git leaves its object files read-only
        raise subprocess.TimeoutExpired(command, options["timeout"])
    git.clone = stalls

    with pytest.raises(run_scan.CloneFailed, match=f"^couldn't clone {re.escape(URL)}: git didn't finish within 300 s$"):
        run_scan.clone_repo(URL)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("output", ["", "HEAD\n", "a975ef6\n", COMMIT.upper() + "\n"])
def test_a_commit_that_isnt_a_full_hash_is_refused(output, git, tmp_path):
    git.commit = output

    with pytest.raises(run_scan.CloneFailed, match="which isn't a commit hash"):
        run_scan.clone_repo(URL)
    assert list(tmp_path.iterdir()) == []


def test_without_git_a_url_is_a_clear_error(git, monkeypatch, tmp_path):
    monkeypatch.setattr(run_scan.shutil, "which", lambda name: None)

    with pytest.raises(run_scan.CloneFailed, match="git isn't installed or isn't on PATH"):
        run_scan.clone_repo(URL)
    assert git.calls == [] and list(tmp_path.iterdir()) == []


@pytest.mark.skipif(shutil.which("git") is None, reason="git isn't installed")
def test_git_itself_refuses_every_transport_but_https(monkeypatch, tmp_path):
    source, temp = tmp_path / "source", tmp_path / "temp"
    source.mkdir()
    temp.mkdir()
    (source / "a.py").write_text("email = None\n", encoding="utf-8")
    identity = ["-c", "user.name=Preflight", "-c", "user.email=preflight@example.invalid", "-c", "commit.gpgsign=false"]
    for command in (["init", "-q"], ["add", "."], [*identity, "commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", *command], cwd=source, check=True, capture_output=True)
    monkeypatch.setattr(run_scan, "_run", subprocess.run)  # the real git, on a repo on this machine
    monkeypatch.setattr(run_scan, "check_url", lambda url: url)  # as if the first guard had let file:// through
    monkeypatch.setattr(tempfile, "tempdir", str(temp))

    with pytest.raises(run_scan.CloneFailed, match="fatal: transport 'file' not allowed"):
        run_scan.clone_repo(source.as_uri())
    assert list(temp.iterdir()) == []


@pytest.mark.skipif(shutil.which("git") is None, reason="git isn't installed")
def test_as_a_person_runs_it_a_clone_that_cant_connect_ends_cleanly_and_leaves_no_folder(tmp_path):
    # The real command line and the real git, pointed at a closed local port, so nothing leaves this machine.
    code, out, err = run_cli("https://127.0.0.1:9/o/r", PYTHONIOENCODING="utf-8", NO_PROXY="*", TMP=str(tmp_path),
                             TEMP=str(tmp_path), TMPDIR=str(tmp_path))

    assert (code, out) == (1, "")
    [cloning, failed, end] = err.split("\n")
    assert cloning == "INFO run_scan: cloning https://127.0.0.1:9/o/r, shallow, with up to 300 s to finish"
    assert failed.startswith("run_scan.py: error: couldn't clone https://127.0.0.1:9/o/r: fatal: unable to access "
                             "'https://127.0.0.1:9/o/r/': ")
    assert end == "" and list(tmp_path.iterdir()) == []


def test_a_url_scan_is_the_scan_of_its_clone_with_the_commit_in_repo_commit_sha(monkeypatch, capsys):
    monkeypatch.setattr(run_scan, "clone_repo", lambda url: (BROKEN_SHOP, COMMIT) if url == URL else pytest.fail(url))
    expected = agent.scan_repo(BROKEN_SHOP)
    assert expected["repo"]["commit_sha"] is None
    expected["repo"]["commit_sha"] = COMMIT

    assert run_scan.main([URL, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == expected
    assert run_scan.main([URL]) == 0
    assert capsys.readouterr().out == run_scan.summary(expected) + "\n"
    assert run_scan.summary(expected).startswith(f"Repo: {BROKEN_SHOP} at commit {COMMIT}, 5 files scanned, ")


@pytest.mark.parametrize("target", ["ext::sh -c touch% pwned", "git@github.com:o/r.git", "file:///C:/repo"])
def test_a_url_that_wont_be_cloned_is_refused_before_anything_runs(target, git, monkeypatch, capsys):
    monkeypatch.setattr(agent, "scan_repo", lambda path: pytest.fail(f"{path} was scanned"))

    with pytest.raises(SystemExit) as refused:
        run_scan.main([target])
    assert refused.value.code == 2 and git.calls == []
    assert NOT_HTTPS in capsys.readouterr().err


# A clone is removed once its scan is done: the state records the commit, nothing
# after Agent 1 reads the files, and 76 kept clones, 211 MB, had piled up in the temp folder.

def test_a_url_scan_removes_its_clone_once_the_scan_is_done_and_keeps_the_commit(git, tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="run_scan")
    scan, read = agent.scan_repo, []
    monkeypatch.setattr(agent, "scan_repo", lambda folder: read.append((folder, folder.is_dir())) or scan(folder))

    state = run_scan.scan_target(URL)

    [(folder, there)] = read
    assert there and folder.parent.parent == tmp_path       # the scan read the clone while it was there
    assert state["repo"]["commit_sha"] == COMMIT
    assert list(tmp_path.iterdir()) == []                   # and nothing of it is left
    assert f"removed the clone at {folder}: the state records the commit it was scanned at" in caplog.messages


def test_a_clone_is_removed_even_when_its_scan_never_finishes(git, tmp_path, monkeypatch):
    def interrupted(folder):
        raise KeyboardInterrupt                             # Ctrl+C in the middle of the scan
    monkeypatch.setattr(agent, "scan_repo", interrupted)

    with pytest.raises(KeyboardInterrupt):
        run_scan.scan_target(URL)
    assert list(tmp_path.iterdir()) == []


def test_a_local_folder_is_never_removed_whatever_it_is_called(tmp_path):
    folder = tmp_path / "preflight_clone_abc" / "shop"     # named like a clone, and passed in by the person
    folder.mkdir(parents=True)
    (folder / "app.py").write_text("email = None\n", encoding="utf-8")

    run_scan.scan_target(str(folder))

    assert (folder / "app.py").is_file()


def test_only_a_temp_folder_clone_repo_made_is_ever_removed(monkeypatch, tmp_path):
    """Tests hand scan_target a fixture as a URL's clone: that folder, and the folder it sits in, must survive."""
    folder = tmp_path / "fixtures" / "shop"
    folder.mkdir(parents=True)
    (folder / "app.py").write_text("email = None\n", encoding="utf-8")
    monkeypatch.setattr(run_scan, "clone_repo", lambda url: (folder, COMMIT))

    state = run_scan.scan_target(URL)

    assert state["repo"]["commit_sha"] == COMMIT and (folder / "app.py").is_file()


def test_run_scan_py_leaves_no_clone_behind(git, tmp_path, capsys):
    assert run_scan.main([URL, "--json"]) == 0

    assert json.loads(capsys.readouterr().out)["repo"]["commit_sha"] == COMMIT
    assert list(tmp_path.iterdir()) == []


def test_a_failed_clone_ends_the_run_without_a_scan(monkeypatch, capsys):
    def fails(url):
        raise run_scan.CloneFailed("couldn't clone https://github.com/o/r: fatal: repository not found")
    monkeypatch.setattr(run_scan, "clone_repo", fails)
    monkeypatch.setattr(agent, "scan_repo", lambda path: pytest.fail(f"{path} was scanned"))

    assert run_scan.main(["https://github.com/o/r"]) == 1
    assert capsys.readouterr() == ("", "run_scan.py: error: couldn't clone https://github.com/o/r: fatal: repository not found\n")


# The modules a scan could reach the network or start a process with. The scanning pipeline imports none of them (C7):
# git runs in run_scan.py only, and the two network clients that are allowed stay where the rules put them.
NETWORK_AND_PROCESS_MODULES = {"subprocess", "socket", "ssl", "urllib", "http", "httpx", "requests", "ftplib", "smtplib",
                               "xmlrpc", "multiprocessing", "asyncio", "webbrowser", "pty", "git", "pygit2", "dulwich"}
PROCESS_CALLS = {"system", "popen", "startfile", "posix_spawn", "posix_spawnp", *(f"exec{suffix}" for suffix in (
    "l", "le", "lp", "lpe", "v", "ve", "vp", "vpe")), *(f"spawn{suffix}" for suffix in ("l", "le", "lp", "lpe", "v", "ve",
                                                                                         "vp", "vpe"))}


def test_the_scanning_pipeline_has_no_network_or_process_code_of_its_own():
    imported, called = {}, []
    for module in sorted(Path(agent.__file__).resolve().parent.glob("*.py")):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                imported.setdefault(name.split(".")[0], set()).add(module.name)
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os"
                    and node.attr in PROCESS_CALLS):
                called.append(f"{module.name}: os.{node.attr}")

    assert {name: files for name, files in imported.items() if name in NETWORK_AND_PROCESS_MODULES} == {}
    assert called == []
    assert imported["openai"] == {"interpret.py"}  # C1's one call
    assert imported["langchain_core"] == {"agent.py"}  # behind C3's tracing guard


# ---------------------------------------------------------------------------
# A bundled library in the terminal
# ---------------------------------------------------------------------------

def test_a_bundled_library_is_one_row_of_the_scan_status_however_many_files_it_has():
    from scanner.collect import BUNDLED_SKIP

    reason = "unreadable: " + BUNDLED_SKIP.format(library="CKEditor")
    lines = run_scan._scan_status({"tools": {"collect_files": "partial"}, "skipped": [
        {"tool": "collect_files", "source": f"app/static/ckeditor/lang/{code}.js", "reason": reason}
        for code in ("ar", "en", "fr")]})

    assert "  skipped: 3" in lines
    rows = [line for line in lines if "CKEditor" in line]
    assert len(rows) == 1 and "3 files" in rows[0]


def test_a_bundled_librarys_skips_are_folded_out_of_the_terminal():
    record = logging.LogRecord("scanner.collect", logging.WARNING, __file__, 1, "x", None, None)
    assert run_scan.FoldBundledLibraries().filter(record)
    record.bundled_library = "CKEditor"
    assert not run_scan.FoldBundledLibraries().filter(record)
