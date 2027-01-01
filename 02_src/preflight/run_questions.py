"""Ask a founder Agent 2's questions about their repo in the terminal, and save the answers with the scan.

    preflight/.venv/Scripts/python.exe preflight/run_questions.py <folder-or-https-url> [--out FILE]

Agent 2's hand-run command, beside run_scan.py: the part of Preflight a founder reads.
It reaches a scan only through ``run_scan.scan_target``, the same function run_scan.py uses, so a URL is cloned under the
same rules and there's no second path to git; this file has no git or network code of its own, and a test checks.
``generate_questions`` then picks the questions, ``clarify.terminal`` asks them, ``process_answers`` records the answers,
and the whole state, Agent 1's scan with Agent 2's questions and answers, is saved as JSON, ready for Agent 3.

The file is never saved over an earlier one, and never inside the repo being scanned, where a later scan would read the
saved answers as the repo's own code. Both are refused before the scan whenever the file's path is already known, so a
refused run costs no scan, no clone and no labelling request. Only a URL's default name waits for the clone whose folder
names it, and is checked before the first question. Every file is created exclusively, so one that appears at that path
while the founder answers is left alone, and the state is saved beside it. Every part can be skipped, and a skipped part
is saved as unanswered. Ctrl+C before the end saves nothing.

Output is UTF-8 whatever the console's code page, and so is what the founder
types when it arrives through a pipe, with any byte-order mark at its start dropped. When it does arrive through a pipe,
each typed line is shown after its prompt, so the transcript reads as the founder saw it.
"""

import argparse
import itertools
import json
import logging
import sys
from pathlib import Path

import run_scan  # imports scanner.agent first, so LangSmith tracing is off before LangChain loads (C3)
from clarify import terminal
from clarify.agent import generate_questions, process_answers

# What each status in question_status means for a question that wasn't asked.
NOT_ASKED = {
    "failed": "it couldn't be built; the log says why",
    "over_limit": "more required questions triggered than there are places for",
    "no_evidence": "the scan found nothing in the code to cite",
    "not_run": "LangSmith tracing was on, so nothing was generated",
}


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if hasattr(sys.stdin, "reconfigure"):
        # utf-8-sig drops the byte-order mark PowerShell 5.1 starts a pipe with, which would otherwise be read as part of
        # the first answer and push every answer after it one part early.
        sys.stdin.reconfigure(encoding="utf-8-sig", errors="replace")
    parser = argparse.ArgumentParser(prog="run_questions.py",
                                     description="Scan a local folder or a public repo, ask the founder Agent 2's "
                                                 "questions, and save the state with their answers as JSON.")
    parser.add_argument("repo", help="a local folder, or a public repo's https:// URL")
    parser.add_argument("--out", help="the JSON file to save the state in (default: <repo>.preflight.json in the "
                                      "current folder); an existing file is never overwritten")
    parser.add_argument("--brief", action="store_true",
                        help="show just each question and its options, without why it's asked or where in the code it "
                             "came from: for demos and repeat runs")
    args = parser.parse_args(argv)
    # A path known before the scan is checked before it, so a refused run costs no scan, no clone and no labelling
    # request. Only a URL's default name waits: its clone's folder names it.
    folder = None if run_scan.looks_like_url(args.repo) else Path(args.repo).expanduser().resolve()
    out = Path(args.out).expanduser() if args.out else _named_after(folder) if folder else None
    if out is not None and (problem := _unsafe_to_save(out, folder)):
        parser.error(problem)
    try:
        state = run_scan.scan_target(args.repo)
    except (run_scan.UnsafeUrl, run_scan.NotAFolder) as refused:
        parser.error(str(refused))
    except run_scan.CloneFailed as failed:
        sys.stderr.write(f"{parser.prog}: error: {failed}\n")
        return 1
    repo = Path(state["repo"]["path"])
    if out is None:
        out = _named_after(repo)
        if problem := _unsafe_to_save(out, repo):
            parser.error(problem)

    state = generate_questions(state)
    commit = state["repo"]["commit_sha"]
    _say(f"Preflight's questions about {repo}" + (f" at commit {commit}" if commit else ""))
    try:
        answers = terminal.ask(state, _read, _say, brief=args.brief)
    except KeyboardInterrupt:
        sys.stderr.write(f"\n{parser.prog}: stopped before the answers were saved, so nothing was written\n")
        return 130
    state = process_answers(state, answers)
    saved_at = _save(state, out)

    _say("")
    if saved_at != out:
        _say(f"{out} appeared while you were answering, so it was left alone and the state was saved beside it.")
    for question_id, status in state["question_status"].items():
        if status in NOT_ASKED:
            _say(f"Not asked: {question_id} ({status}: {NOT_ASKED[status]})")
    parts = [part for answer in state["answers"] for part in answer["parts"]]
    answered = sum(part["status"] == "answered" for part in parts)
    _say(f"Saved to {saved_at}: {len(state['questions'])} question{'' if len(state['questions']) == 1 else 's'}, "
         f"{answered} of {len(parts)} parts answered, {len(parts) - answered} skipped.")
    return 0


def _named_after(repo: Path) -> Path:
    """The file the state is saved in when --out isn't given: named after the repo's folder, in the current folder."""
    return Path(f"{repo.name}.preflight.json")


def _unsafe_to_save(out: Path, repo: Path | None) -> str | None:
    """Why the state can't be saved at out, or None. repo is None for a URL not cloned yet: its folder doesn't exist."""
    if out.exists():
        return (f"{out} already exists, so nothing was asked: pass --out with a new file, so no earlier answers are "
                "overwritten")
    if not out.resolve().parent.is_dir():
        return f"{out.parent} isn't a folder, so nothing was asked: pass --out with a file in a folder that exists"
    if repo is not None and out.resolve().is_relative_to(repo.resolve()):
        return (f"{out} is inside the repo being scanned, so nothing was asked: a later scan would read the saved answers "
                "as the repo's own code. Pass --out with a file outside it")
    return None


def _save(state: dict, out: Path) -> Path:
    """Save the state in a new file at out, or beside it if a file appeared there while the founder was answering.

    Every file is created exclusively: a second run saving to the same name at the same
    time never writes over the first one's answers, and this run's answers are kept too, at the first free name beside
    it. Returns where the state went.
    """
    text = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    beside = (out.with_name(f"{out.stem}-{number}{out.suffix}") for number in itertools.count(2))
    for place in itertools.chain([out], beside):
        try:
            with place.open("x", encoding="utf-8") as file:
                file.write(text)
        except FileExistsError:
            continue
        return place


def _read(prompt: str) -> str:
    """One line the founder typed, read only once the question and its prompt are on the screen.

    The prompt goes down stdout after its question's lines, and is flushed before a key is read. input() isn't used:
    on a console, CPython writes its prompt to stderr (Parser/myreadline.c). So the options and their prompt would
    reach the screen by two routes, and a key typed while they drew would land among the options.
    Through a pipe nothing echoes what's typed, so it's shown after its prompt.
    """
    sys.stdout.write(prompt)
    sys.stdout.flush()
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    line = line.removesuffix("\n")
    if not sys.stdin.isatty():
        _say(line)
    return line


def _say(line: str) -> None:
    """Show one line, flushed at once, so nothing written is left waiting to reach the screen."""
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    run_scan.fold_bundled_libraries()
    # The INFO lines say what was cloned and at which commit, and which model labelled the scan.
    for name in ("run_scan", "scanner"):
        logging.getLogger(name).setLevel(logging.INFO)
    sys.exit(main())
