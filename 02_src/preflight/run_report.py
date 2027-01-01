"""Run all five agents on a repo and print the founder's report in the terminal.

    preflight/.venv/Scripts/python.exe preflight/run_report.py <folder-or-https-url> [--out FILE] [--brief]
    preflight/.venv/Scripts/python.exe preflight/run_report.py --from-state FILE [--out FILE]

The whole pipeline in one command, the way a founder would run it: Agent 1 scans, Agent 2 asks its questions here in
the terminal, Agent 3 finds the articles, Agent 4 judges each point and Agent 5 turns the findings into a plan. Then
the report: the launch verdict first, the fixes in priority order with the file and line to change, the things to
confirm, and the disclaimer. The whole state is saved as JSON beside the report, because the saved state is the
record: the report regenerates from it, and never by running anything again.

**Every stage is an existing entry point, and there is no second code path.** The scan is ``run_scan.scan_target``,
the one function that clones or scans for every command (C7); the questions are ``clarify.agent.generate_questions``
asked through ``clarify.terminal`` with run_questions.py's own reading and saving rules, imported rather than copied;
Agent 3 is ``rag.agent3.run_agent3``; Agent 4 is ``judge.agent.run_judge``; Agent 5 is ``advise.agent.run_advisor``.
This file holds no git, network or model code of its own, and a test checks.

``--from-state`` starts from a saved state and runs only the stages it lacks: a file with Agents 1 and 2 gets
Agents 3, 4 and 5; one Agent 3 already appended to gets 4 and 5; one with a plan already is simply printed. A stage
that is present is never run again, because the state is append-only and each agent refuses to write twice.

Agents 1, 3 and 4 call OpenAI and need OPENAI_API_KEY (C1, C8); Agent 3 also needs the union venv C4' describes.
Without the key, ``--from-state`` on a state Agent 3 has already written still works up to the Judge, which then
records every point failed rather than crashing -- downstream always receives something contract-shaped.

Output is UTF-8 whatever the console's code page, and typed answers are
read the way run_questions.py reads them.
"""

import argparse
import json
import logging
import sys
import warnings
from pathlib import Path

import run_scan  # imports scanner.agent first, so LangSmith tracing is off before LangChain loads (C3)
import run_questions
from clarify import terminal
from clarify.agent import generate_questions, process_answers
from judge.agent import run_judge      # puts agent3/ on the path, so rag.* imports resolve below
from judge import rules
from advise.agent import run_advisor
from advise import wording as advice

logger = logging.getLogger("run_report")

# Which key says a stage has already run, in pipeline order.
STAGES = (("questions", "answers"), ("researcher", "legal_points"), ("judge", "findings"), ("advisor", "action_plan"))

SEVERITY_WORDS = {"high": "high", "medium": "medium", "low": "low", "none": ""}
EFFORT_WORDS = {"small": "small effort", "medium": "medium effort", "large": "large effort"}


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8-sig", errors="replace")
    parser = argparse.ArgumentParser(prog="run_report.py",
                                     description="Run all five Preflight agents on a repo and print the founder's "
                                                 "report: the launch verdict, the fixes, the things to confirm.")
    parser.add_argument("repo", nargs="?", help="a local folder, or a public repo's https:// URL")
    parser.add_argument("--from-state", metavar="FILE", help="start from a saved state and run only the stages it lacks")
    parser.add_argument("--out", help="the JSON file to save the whole state in (default: <repo>.preflight.json, or "
                                      "<state>.report.json with --from-state); an existing file is never overwritten")
    parser.add_argument("--brief", action="store_true",
                        help="show just each question and its options, without why it's asked or where it came from")
    args = parser.parse_args(argv)
    if bool(args.repo) == bool(args.from_state):
        parser.error("give a repo to scan, or --from-state FILE, and not both")

    if args.from_state:
        source = Path(args.from_state).expanduser()
        try:
            state = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError) as failed:
            parser.error(f"could not read {source}: {failed}")
        if "repo" not in state or "scan_status" not in state:
            parser.error(f"{source} is not a saved Preflight state: it has no scan")
        out = Path(args.out).expanduser() if args.out else source.with_name(f"{source.stem}.report.json")
        repo = Path(state["repo"]["path"])
        if problem := run_questions._unsafe_to_save(out, None):
            parser.error(problem)
    else:
        folder = None if run_scan.looks_like_url(args.repo) else Path(args.repo).expanduser().resolve()
        out = Path(args.out).expanduser() if args.out else run_questions._named_after(folder) if folder else None
        if out is not None and (problem := run_questions._unsafe_to_save(out, folder)):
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
            out = run_questions._named_after(repo)
            if problem := run_questions._unsafe_to_save(out, repo):
                parser.error(problem)

    try:
        state = run_pipeline(state, repo, brief=args.brief, say=run_questions._say, read=run_questions._read)
    except KeyboardInterrupt:
        sys.stderr.write(f"\n{parser.prog}: stopped before the report, so nothing was written\n")
        return 130
    except StageFailed as failed:
        sys.stderr.write(f"{parser.prog}: error: {failed}\n")
        return 1

    saved_at = run_questions._save(state, out)
    run_questions._say("")
    run_questions._say(report(state))
    run_questions._say(f"The whole state, every finding and article behind this report, is saved at {saved_at}.")
    return 0


class StageFailed(RuntimeError):
    """An agent could not run, and the reason is one the founder can act on."""


def run_pipeline(state: dict, repo: Path, brief: bool, say, read) -> dict:
    """Run the stages the state lacks, in order, each through its own entry point. Returns the finished state."""
    if "answers" not in state:
        state = generate_questions(state)
        commit = state["repo"]["commit_sha"]
        say(f"Preflight's questions about {repo}" + (f" at commit {commit}" if commit else ""))
        answers = terminal.ask(state, read, say, brief=brief)
        state = process_answers(state, answers)
        say("")
    else:
        say(f"Starting from your saved answers about {repo}.")

    if "legal_points" not in state:
        say("Finding the articles of the Law that each finding turns on...")
        state = researcher(state)
    if "findings" not in state:
        say("Judging each point...")
        state = run_judge(state)
    if "action_plan" not in state:
        state = run_advisor(state)
    return state


def researcher(state: dict) -> dict:
    """Agent 3, through its own entry point. Imported here because it needs numpy and faiss (C4'), which a run that
    starts from a state Agent 3 has already written never loads."""
    try:
        from rag.agent3 import run_agent3
        from rag.embeddings import CannotSpend
    except ImportError as missing:
        raise StageFailed(f"Agent 3 needs the packages in requirements.txt installed in this venv ({missing})")
    try:
        return run_agent3(state)
    except CannotSpend as spent:              # no credit, or the spend limit: no key or index is missing
        raise StageFailed(f"Agent 3 could not run: {spent.said}") from spent
    except Exception as failed:  # noqa: BLE001 - the reason is what the founder needs, not a traceback
        raise StageFailed(f"Agent 3 could not run ({type(failed).__name__}: {failed}). It needs OPENAI_API_KEY set "
                          f"and the index built") from failed


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def report(state: dict) -> str:
    """The founder's report, as plain text: the verdict, the fixes, the things to confirm, the disclaimer."""
    repo = state["repo"]
    lines = [f"PREFLIGHT REPORT  ·  {Path(repo['path']).name}"
             + (f"  ·  commit {repo['commit_sha'][:10]}" if repo.get("commit_sha") else ""),
             "=" * 76, "",
             f"LAUNCH VERDICT:  {state['verdict'].upper()}",
             _wrap(state["verdict_reason"], indent="  "), ""]

    # Agent 5 ranks fixes and confirmations together, by severity and then effort, and the state keeps that rank.
    # The report prints the fixes first and the confirmations after, each list in Agent 5's order, and numbers them
    # in the order a founder reads them. Presentation only, like clarify/display.py: the saved state is unchanged.
    fixes = [action for action in state["action_plan"] if action["kind"] == advice.FIX]
    confirms = [action for action in state["action_plan"] if action["kind"] == advice.CONFIRM]
    numbered = {id(action): number for number, action in enumerate(fixes + confirms, start=1)}

    lines.append("WHAT TO FIX  (in priority order)")
    lines.append("-" * 76)
    if fixes:
        for action in fixes:
            lines += _action(action, numbered[id(action)], state)
    else:
        lines.append("  Nothing we can call a violation.")
    lines.append("")

    lines.append("THINGS TO CONFIRM  (not settled by the code or your answers)")
    lines.append("-" * 76)
    if confirms:
        for action in confirms:
            lines += _action(action, numbered[id(action)], state)
    else:
        lines.append("  Nothing left to confirm.")
    lines.append("")

    unjudged = [ref for ref, status in state["judge_status"]["points"].items() if status in ("failed", "not_run")]
    if unjudged:
        lines.append(f"NOT JUDGED  ({len(unjudged)} point{'s' if len(unjudged) != 1 else ''} could not be judged, "
                     "which is our failure and not a gap in your code)")
        for ref in unjudged:
            lines.append(f"  · {ref}")
        lines.append("")

    lines.append("DISCLAIMER")
    lines.append("-" * 76)
    lines.append(_wrap(state["disclaimer"], indent="  "))
    return "\n".join(lines)


def _action(action: dict, number: int, state: dict) -> list[str]:
    tag = ", ".join(word for word in (SEVERITY_WORDS.get(action["severity"], action["severity"]),
                                      EFFORT_WORDS.get(action["effort"], action["effort"])) if word)
    lines = [_wrap(f"{action['title']}   [{tag}]", indent=f"{number:>2}. ", rest="    ")]
    if action["where"]:
        places = ", ".join(f"{place['source']}:{place['line']}" for place in action["where"])
        lines.append(_wrap(f"where: {places}", indent="    "))
    elif rested_on := _answers_rested_on(action, state):
        lines.append(_wrap(f"where: {rested_on}", indent="    "))
    for text in action["what_to_change"].split("\n"):
        if text.startswith("Confirm "):
            lines.append(_wrap(text, indent="      - ", rest="        "))
        else:
            lines.append(_wrap(text, indent="    "))
    if len(action["finding_refs"]) > 1:
        lines.append(f"    ({len(action['finding_refs'])} findings, one fix)")
    lines.append("")
    return lines


def _answers_rested_on(action: dict, state: dict) -> str:
    """For an item with no line of code: the questions its findings rest on, as the founder was asked them.

    The check that a legal basis covers every use is about the founder's own answer, which has no line. It printed no
    "where" at all, or on clean_shop the first consent line its point happened to cite, and now it names the question:
   by the number the terminal gave it, with each part in its own words, in the order
    the findings cite them. The pointers are read through the one resolver. "" when the item rests on no answer either,
    as the files the scan skipped do, which name themselves.
    """
    findings = {finding["finding_ref"]: finding for finding in state.get("findings", [])}
    questions = state.get("questions", [])
    numbers = {question["id"]: number for number, question in enumerate(questions, start=1)}
    prompts = {(question["id"], part["id"]): part["prompt"] for question in questions for part in question["parts"]}
    asked: dict[int, list[str]] = {}
    for ref in action["finding_refs"]:
        for pointer, _ in rules.evidence_items(findings.get(ref, {}), state):
            if pointer.get("key") != "answers" or not pointer.get("part_id"):
                continue
            question_id = state["answers"][pointer["index"]]["question_id"]
            said = asked.setdefault(numbers[question_id], [])
            prompt = prompts.get((question_id, pointer["part_id"]), "")
            if prompt and f'"{prompt}"' not in said:
                said.append(f'"{prompt}"')
    if not asked:
        return ""
    parts = sum(max(1, len(said)) for said in asked.values())
    named = [f"question {number}" + (f", {_listed(said)}" if said else "") for number, said in asked.items()]
    return f"your {'answer' if parts == 1 else 'answers'} to " + ", and to ".join(named)


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def _wrap(text: str, indent: str = "", rest: str | None = None, width: int = 76) -> str:
    """Plain word-wrap, so a line a founder reads never runs off the screen."""
    import textwrap
    return textwrap.fill(text, width=width, initial_indent=indent,
                         subsequent_indent=indent if rest is None else rest, break_long_words=False,
                         break_on_hyphens=False)


def agent_3_in_the_log() -> None:
    """Agent 3's retries and fallbacks, in the log beside the other agents' lines.

    Agent 3 reports them with warnings.warn, which by default prints each message once per place, outside the log.
    Captured into logging, every time, with the INFO line Agent 3 writes when a retry succeeds. For run_report.py and
    run_web.py, the two commands that run Agent 3.
    """
    logging.captureWarnings(True)
    warnings.filterwarnings("always", module=r"rag\.")
    logging.getLogger("rag").setLevel(logging.INFO)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    run_scan.fold_bundled_libraries()
    agent_3_in_the_log()
    sys.exit(main())
