"""Run Agent 1 on a local folder or a public repo's https:// URL, and print what it found, for a person to read.

    preflight/.venv/Scripts/python.exe preflight/run_scan.py <folder-or-https-url> [--json]

A hand-run entry point, and C7's one exception: the only command line in Agent 1, and
the only network code besides interpret.py's OpenAI call. A local folder goes straight to ``agent.scan_repo``. A URL is
first cloned by ``clone_repo``, with git, into a fresh temp folder, and that folder goes to ``scan_repo`` the same way;
the clone's commit then fills ``repo.commit_sha``, and the folder is removed once the scan is over, because the commit
is what reproduces it. ``scan_repo``, ``agent.py`` and the six tools never see a URL, so the
scanning pipeline stays local-filesystem only. ``scan_target`` does all of that, and Agent 2's run_questions.py calls it
too, so both commands reach a scan the same way: one code path, no second copy.

``scan_repo`` runs the six tools in their fixed order and ends in ``interpret.label``, the scan's one LLM call (C1).
Nothing here labels anything again. The summary shows only what the returned state holds, because the state is all
Agents 2 to 5 will read.

Labelling needs ``OPENAI_API_KEY`` and sends the scan's redacted findings to OpenAI (C3). Without the key the scan still
runs, every label reads "(not labelled)", and the log says why.

Output is written as UTF-8 whatever the console's code page, because every state carries Arabic in
``consent_signals.searched_for`` (C6), which a cp1252 stream can't encode. The
summary or the JSON goes to stdout, and the log to stderr: this file's and the scanner's INFO lines and up, everything
else's WARNINGs.
"""

import argparse
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from scanner import agent  # the first scanner import, so its guard turns LangSmith tracing off before LangChain loads (C3)
from scanner import collect
from scanner.redact import redact

logger = logging.getLogger("run_scan")

# What each consent kind shows (E5), in the contract's order.
KINDS = {
    "ui_prompt": "they asked",
    "server_check": "they enforced it",
    "storage": "they can prove it",
    "policy_doc": "a notice exists",
    "other": "a term matched, and nothing more is known",
}

# What each unknowns topic (E10) leaves for Agent 2 to ask the founder.
UNKNOWNS = {
    "purpose_of_processing": "why the app processes personal data",
    "legal_basis": "the legal basis for processing it",
    "retention_period": "how long personal data is kept",
    "consent_mechanism": "how consent is asked for, checked and recorded",
}

# What a tool's status says about the list it filled. ok needs no note.
STATUSES = {
    "partial": "some files weren't fully read",
    "failed": "nothing was read",
    "not_run": "it never ran",
}
LABELLING_FAILED = "labelling failed, so every label is empty; the log says why"
BUNDLED_ROW = "part of a bundled copy of {library}, not read as the founder's code"

NOT_LABELLED = "(not labelled)"
MODEL_GUESS = "model's guess, not evidence"

# A shallow clone takes seconds (microblog: 1.5 s). Five minutes allows a large repo on a slow link, and
# still ends a clone that has stalled.
CLONE_TIMEOUT_SECONDS = 300
COMMIT_TIMEOUT_SECONDS = 30

# git's environment for every command it runs here. GIT_ALLOW_PROTOCOL outranks any protocol setting in git's config, so
# git itself refuses every transport but https, whatever a redirect or a url.insteadOf rule turns the URL into: the
# second guard behind check_url, including against transport helpers such as ext::, which run a command. Nothing may
# prompt for a username or token, because private repos aren't supported, and Git LFS doesn't download large files the
# scan won't read.
GIT_ENVIRONMENT = {
    "GIT_ALLOW_PROTOCOL": "https",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ASKPASS": "",
    "SSH_ASKPASS": "",
    "GCM_INTERACTIVE": "never",
    "GIT_LFS_SKIP_SMUDGE": "1",
}
# Credential helpers are reset, so a login stored on the machine isn't used either. Long paths let a Windows clone check
# out a deeply nested file.
GIT_CONFIG = ("-c", "credential.helper=", "-c", "core.longpaths=true")

PRIVATE_HINT = ("The repo may be private or may not exist: run_scan.py clones public repos only, so check the URL, or "
                "clone a private repo yourself with git and pass its folder")

# What git would read as a remote rather than a folder: a scheme (https://, ssh://, file://), a transport helper (ext::),
# or git's host:path form (git@github.com:owner/repo). A drive letter (C:\ or C:/) is one character, so it isn't one.
_REMOTE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+(?:://|::)|[^/\\:]{2,}:")
# Credential-shaped text in any URL, masked wherever a URL is logged or shown: everything between :// and the last @
# before a space or a quote (a username, a token or both, even one holding a slash), and any query or fragment.
_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s'\"<>]*@")
_QUERY = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^\s'\"<>?#]*)[?#][^\s'\"<>]*")
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class UnsafeUrl(ValueError):
    """The argument is a URL run_scan.py won't clone, so nothing was run."""


class CloneFailed(RuntimeError):
    """git couldn't clone the repo or read its commit, so nothing was scanned."""


class NotAFolder(ValueError):
    """The argument is neither a local folder nor a URL, so nothing was scanned."""


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(prog="run_scan.py",
                                     description="Scan a local folder or a public repo with Agent 1 and print what it found.")
    parser.add_argument("repo", help="a local folder, or a public repo's https:// URL")
    parser.add_argument("--json", action="store_true",
                        help="print the whole state object as JSON instead of the summary")
    args = parser.parse_args(argv)
    try:
        state = scan_target(args.repo)
    except (UnsafeUrl, NotAFolder) as refused:
        parser.error(str(refused))
    except CloneFailed as failed:
        sys.stderr.write(f"{parser.prog}: error: {failed}\n")
        return 1
    sys.stdout.write((json.dumps(state, ensure_ascii=False, indent=2) if args.json else summary(state)) + "\n")
    return 0


def scan_target(target: str) -> dict:
    """Scan a local folder, or clone a public https:// repo and scan its clone, and return the state.

    The one way into a scan for the hand-run commands: run_scan.py and run_questions.py both come through here, so a
    URL is cloned under one set of rules, and neither has a second path to git. Anything git would read as a remote is
    cloned or refused, never scanned as a folder. Raises UnsafeUrl for a URL that won't be cloned, CloneFailed when git
    fails, and NotAFolder for anything else that isn't a local folder, each before anything is scanned.

    A clone is removed as soon as its scan is over, finished or not: nothing after
    Agent 1 reads the files, and the state records the commit the findings cite, so the lines can be read again by
    cloning that commit. A local folder is never removed.
    """
    commit = None
    if looks_like_url(target):
        folder, commit = clone_repo(target)
    else:
        folder = Path(target).expanduser()
        if not folder.is_dir():
            raise NotAFolder(f"{target} isn't a local folder or an https:// URL")
    try:
        state = agent.scan_repo(folder)
    finally:
        _remove_clone(folder)
    if commit is not None:
        # scan_repo never runs git (C7), so the clone's commit is recorded here, in the contract's own field.
        state["repo"]["commit_sha"] = commit
    return state


# ---------------------------------------------------------------------------
# Cloning a public repo: the network code, kept out of the scanning pipeline (C7)
# ---------------------------------------------------------------------------

def looks_like_url(argument: str) -> bool:
    """Whether git would read the argument as a remote. Anything that looks like one is cloned or refused, never scanned
    as a folder."""
    return bool(_REMOTE.match(argument))


def clone_repo(url: str) -> tuple[Path, str]:
    """Clone a public https:// repo, shallow, into a fresh temp folder, and return the clone's folder and commit.

    ``check_url`` runs first, and git runs with only https allowed and no way to ask for credentials. The clone goes in the
    system's temp folder, never the working directory, and scan_target removes it once its scan is over, which is why
    the folder is recorded in _CLONES. A failed clone's folder is removed here.
    """
    url = check_url(url)
    git = shutil.which("git")
    if git is None:
        raise CloneFailed("git isn't installed or isn't on PATH, so the repo can't be cloned")
    workdir = Path(tempfile.mkdtemp(prefix="preflight_clone_"))
    folder = workdir / _folder_name(url)
    logger.info("cloning %s, shallow, with up to %d s to finish", shown(url), CLONE_TIMEOUT_SECONDS)
    try:
        _git([git, *GIT_CONFIG, "clone", "--depth", "1", "--no-recurse-submodules", "--", url, str(folder)],
             workdir, CLONE_TIMEOUT_SECONDS, f"couldn't clone {shown(url)}")
        commit = _git([git, "-C", str(folder), "rev-parse", "HEAD"], workdir, COMMIT_TIMEOUT_SECONDS,
                      f"couldn't read the commit {shown(url)} was cloned at").strip()
        if not _COMMIT.fullmatch(commit):
            raise CloneFailed(f"git gave {shown(commit)!r} as the commit {shown(url)} was cloned at, which isn't a commit hash")
    except BaseException:
        _remove(workdir)
        raise
    _CLONES.add(workdir)
    logger.info("cloned %s at commit %s into %s", shown(url), commit, folder)
    return folder, commit


def check_url(url: str) -> str:
    """Return the URL for git, or raise UnsafeUrl saying why it won't be cloned.

    Only a public https:// URL passes. git reads more than web addresses: a transport helper such as ext:: runs a command,
    file:// reads this machine's disk, and ssh:// and git@host:path sign in with keys. A URL with credentials is refused
    whole, never stripped and reused, and so is any '@', so no URL parser can find a host in it that git doesn't. Spaces,
    control characters, a query and a fragment have no place in a clone URL either.
    """
    if not url.lower().startswith("https://"):
        raise UnsafeUrl(f"{shown(url)!r} isn't an https:// URL, so nothing was cloned. run_scan.py clones public repos "
                        "over https:// only, never ssh://, git://, file://, ext:: or git@host:path")
    if not url.isascii() or not url.isprintable() or any(character.isspace() for character in url):
        raise UnsafeUrl(f"{shown(url)!r} holds spaces, control characters or non-ASCII text, so nothing was cloned")
    if "@" in url:
        raise UnsafeUrl(f"{shown(url)!r} has an @, which puts a username or token in a URL, so nothing was cloned. Don't "
                        "put credentials in a URL: use your system's git credential manager instead. run_scan.py doesn't "
                        "clone private repos yet, so clone one yourself with git and pass its folder")
    if "?" in url or "#" in url:
        raise UnsafeUrl(f"{shown(url)!r} has a query or fragment, so nothing was cloned. Use the repo's plain URL, such "
                        "as https://github.com/owner/repo")
    if not urlsplit(url).hostname:
        raise UnsafeUrl(f"{shown(url)!r} names no host, so nothing was cloned")
    return "https://" + url[len("https://"):]


def shown(text: str) -> str:
    """Text safe to log or show: the credential-shaped parts of any URL masked, then everything redact() masks.

    A second guard, independent of check_url: a refused URL is still named when it's refused, and git's own messages can
    carry a token that a url.insteadOf rule in someone's git config put into the URL.
    """
    return redact(_QUERY.sub(r"\1?[REDACTED]", _USERINFO.sub(r"\1[REDACTED]@", text)))


def _git(command: list[str], cwd: Path, timeout: int, failure: str) -> str:
    """Run one git command in GIT_ENVIRONMENT and return its output, or raise CloneFailed with git's reason, masked."""
    try:
        run = _run(command, cwd=cwd, env=os.environ | GIT_ENVIRONMENT, capture_output=True, text=True, encoding="utf-8",
                   errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CloneFailed(f"{failure}: git didn't finish within {timeout} s") from None
    except OSError as error:
        raise CloneFailed(f"{failure}: git couldn't be run ({error})") from None
    if run.returncode != 0:
        lines = [line.strip() for line in run.stderr.split("\n") if line.strip()]
        reason = shown(lines[-1]) if lines else f"git exited with code {run.returncode}"
        hint = f". {PRIVATE_HINT}" if "terminal prompts disabled" in run.stderr else ""
        raise CloneFailed(f"{failure}: {reason}{hint}")
    return run.stdout


# The one place git is run. Tests replace it, so no test can reach the network.
_run = subprocess.run

# The temp folders clone_repo made in this process that are still on disk. scan_target removes each one once its scan
# is over, and nothing else is ever removed: a folder the person passed in is not in here, whatever it is called, and
# neither is a fixture a test hands scan_target in place of a clone.
_CLONES: set[Path] = set()


def _remove_clone(folder: Path) -> None:
    """Remove the temp folder the scanned folder was cloned into, if this process cloned it; otherwise do nothing."""
    workdir = folder.parent
    if workdir in _CLONES:
        _CLONES.discard(workdir)
        _remove(workdir)
        logger.info("removed the clone at %s: the state records the commit it was scanned at", folder)


def _remove(folder: Path) -> None:
    """Remove a clone's temp folder, after its scan or a failed clone. git makes its object files read-only, which
    Windows won't delete as they are."""
    def writable_and_retry(function, path, _):
        os.chmod(path, stat.S_IWRITE)
        function(path)

    try:
        shutil.rmtree(folder, onerror=writable_and_retry)
    except OSError as error:
        logger.warning("couldn't remove the clone's folder %s (%s)", folder, error)


def _folder_name(url: str) -> str:
    """The clone's folder name: the URL's last path segment, without .git, in characters every file system accepts."""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", PurePosixPath(urlsplit(url).path).name.removesuffix(".git")).strip(".")
    return name or "repo"


# ---------------------------------------------------------------------------
# The summary
# ---------------------------------------------------------------------------

def summary(state: dict) -> str:
    """The state as a person reads it: each list with its labels, what the code couldn't show, and how much was read."""
    tools = state["scan_status"]["tools"]
    sections = (
        _repo(state["repo"]),
        _fields(state["personal_data_fields"], tools["personal_data_fields"]),
        _sdks(state["third_party_sdks"], tools["third_party_sdks"], state["label_basis"]),
        _endpoints(state["collection_endpoints"], tools["collection_endpoints"]),
        _consent(state["consent_signals"], tools["consent_signals"]),
        _storage(state["storage_hints"], tools["storage_hints"]),
        _unknowns(state["unknowns"]),
        _scan_status(state["scan_status"]),
    )
    return "\n\n".join("\n".join(lines) for lines in sections)


def _repo(repo: dict) -> list[str]:
    languages = ", ".join(repo["languages"]) or "none recognised"
    commit = f" at commit {repo['commit_sha']}" if repo["commit_sha"] else ""
    return [f"Repo: {repo['path']}{commit}, {repo['files_scanned']} files scanned, languages: {languages}"]


def _fields(fields: list[dict], status: str) -> list[str]:
    rows = [(field["field"], field["category"] or NOT_LABELLED, field["confidence"], _where(field)) for field in fields]
    return _heading("Personal data fields", len(fields), status) + _table(("field", "category", "confidence", "where"), rows)


def _sdks(sdks: list[dict], status: str, label_basis: dict) -> list[str]:
    # The state's label_basis, not this file, says whether data_leaves_country is evidence.
    guess = label_basis.get("third_party_sdks.data_leaves_country") == "model_judgment"
    rows = []
    for sdk in sdks:
        leaves = sdk["data_leaves_country"]
        shown_leaves = f"{leaves} ({MODEL_GUESS})" if leaves and guess else leaves or NOT_LABELLED
        rows.append((sdk["package"], sdk["purpose_guess"], shown_leaves, _where(sdk)))
    header = ("package", "purpose", "data leaves the country", "where")
    return _heading("Third-party SDKs", len(sdks), status) + _table(header, rows)


def _endpoints(endpoints: list[dict], status: str) -> list[str]:
    rows = [(endpoint["route"], "yes" if endpoint["auth_required"] else "no", _where(endpoint),
             ", ".join(endpoint["fields_accepted"]) or "none found") for endpoint in endpoints]
    header = ("route", "auth required", "where", "fields accepted")
    return _heading("Collection endpoints", len(endpoints), status) + _table(header, rows)


def _consent(signals: dict, status: str) -> list[str]:
    evidence = signals["evidence"]
    found = f"found, {len(evidence)} line{'' if len(evidence) == 1 else 's'}" if signals["found"] else "not found"
    lines = [f"Consent: {found}{_incomplete(status)}"]
    if not signals["found"]:
        # Absence is a finding (C6): say what was looked for.
        return [*lines, f"  searched for: {', '.join(signals['searched_for'])}"]
    for kind in [*KINDS, *sorted({item["kind"] for item in evidence} - set(KINDS))]:
        items = [item for item in evidence if item["kind"] == kind]
        meaning = f" ({KINDS[kind]})" if kind in KINDS else ""
        lines.append(f"  {kind}{meaning}: {len(items) or 'none found'}")
        lines += [f"    {_where(item)}  {item['signal']}" for item in items]
    return lines


def _storage(hints: list[dict], status: str) -> list[str]:
    lines = _heading("Storage hints", len(hints), status)
    for hint in hints:
        lines += [f"  {_where(hint)}  {hint['signal']}", f"    {hint['implication'] or NOT_LABELLED}"]
    return lines


def _unknowns(topics: list[str]) -> list[str]:
    rows = [(topic, UNKNOWNS.get(topic, "")) for topic in topics]
    return [f"Unknowns: {len(topics)}, for Agent 2 to ask the founder", *_rows(rows, "  ")]


def _scan_status(scan_status: dict) -> list[str]:
    rows = []
    for tool, status in scan_status["tools"].items():
        meaning = LABELLING_FAILED if tool == "interpret" and status == "failed" else STATUSES.get(status, "")
        rows.append((tool, f"{status}: {meaning}" if meaning else status))
    skipped, libraries = [], {}
    for entry in scan_status["skipped"]:
        library = collect.bundled_library(entry["reason"])
        if library:
            libraries.setdefault((entry["tool"], library), []).append(entry["source"])
        else:
            skipped.append((entry["tool"], entry["source"] or "(no single file)", entry["reason"]))
    # A bundled library is one row however many files it has (flask-base's CKEditor is 142): the state keeps every file.
    for (tool, library), sources in libraries.items():
        where = sources[0] if len(sources) == 1 else f"{len(sources)} files"
        skipped.append((tool, where, BUNDLED_ROW.format(library=library)))
    total = len(scan_status["skipped"])
    return ["Scan status", *_rows(rows, "  "), f"  skipped: {total or 'none'}", *_rows(skipped, "    ")]


class FoldBundledLibraries(logging.Filter):
    """Keep a bundled library's per-file skips out of the terminal, for the three command lines.

    Each file is still one entry in scan_status.skipped, and the founder's report names the library once, under things
    to confirm. In the terminal they would be a wall: flask-base's CKEditor alone is 142 files.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return not getattr(record, "bundled_library", None)


def fold_bundled_libraries() -> None:
    """Add FoldBundledLibraries to every handler the root logger has, once logging is configured."""
    for handler in logging.getLogger().handlers:
        handler.addFilter(FoldBundledLibraries())


def _heading(title: str, count: int, status: str) -> list[str]:
    """A list's heading. It says so when the tool didn't read everything, so an empty list can't pass for a clean repo."""
    return [f"{title}: {count}{_incomplete(status)}"] + ([] if count else ["  none found"])


def _incomplete(status: str) -> str:
    if status == "ok":
        return ""
    return f" (tool {status}: {STATUSES.get(status, 'an unknown status')}, so this may be incomplete)"


def _table(header: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    return _rows([header, *rows], "  ") if rows else []


def _rows(rows: list[tuple[str, ...]], indent: str) -> list[str]:
    """Rows as aligned columns. The last column isn't padded, so one long value doesn't widen the rest."""
    if not rows:
        return []
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]) - 1)]
    return [indent + "".join(cell.ljust(width + 2) for cell, width in zip(row, widths)) + row[-1] for row in rows]


def _where(item: dict) -> str:
    return f"{item['source']}:{item['line']}"


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    fold_bundled_libraries()
    # The INFO lines say what was cloned and at which commit, which model replied, or that nothing needed labelling.
    # DEBUG, every skip, stays off.
    for name in (logger.name, "scanner"):
        logging.getLogger(name).setLevel(logging.INFO)
    sys.exit(main())
