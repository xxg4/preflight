"""Start Preflight's web app on this machine: open the address it prints in a browser.

    preflight/.venv/Scripts/python.exe preflight/run_web.py [--port 8000] [--allow-folders]

The web front end: a founder pastes a public repo's link, answers Agent 2's questions,
and reads the report. Like run_scan.py, run_questions.py and run_report.py it sits outside the pipeline (C7), and the
server in web/ reaches every stage through an existing entry point.

It listens on 127.0.0.1 only, and there is no option to change that: the server can clone repos and spend this
machine's OpenAI credit, so nothing but this machine may reach it. Agents 1, 3 and 4 call OpenAI, so it needs
OPENAI_API_KEY, the union venv C4' describes and Agent 3's index, set up as the README says; without them it
still starts, and names what is missing on the page and here, before a founder answers anything.

Logging is the command lines' own: WARNINGs from everything, and INFO from run_scan and the scanner, which say what was
cloned and which model labelled the scan. A bundled library's per-file skips are folded out, as in the other commands,
and Agent 3's warnings go into the log as run_report.py sends them.
"""

import argparse
import logging
import sys

import run_scan  # first: it imports scanner.agent, whose guard turns LangSmith tracing off before LangChain loads (C3)
import run_report
import uvicorn

from web import jobs as checks
from web.server import create_app

HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(prog="run_web.py",
                                     description="Start Preflight's web app on this machine only.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"the port to listen on (default {DEFAULT_PORT})")
    parser.add_argument("--allow-folders", action="store_true",
                        help="developer switch: let the link box also take a folder on this machine, scanned as the "
                             "command lines scan one (for the fixture repos); off by default")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    run_scan.fold_bundled_libraries()
    for name in ("run_scan", "scanner"):
        logging.getLogger(name).setLevel(logging.INFO)
    run_report.agent_3_in_the_log()

    for problem in checks.problems():
        sys.stderr.write(f"run_web.py: not ready: {problem}\n")
    if args.allow_folders:
        sys.stderr.write("run_web.py: developer switch on: the link box also takes a folder on this machine\n")
    sys.stdout.write(f"Preflight is starting at http://{HOST}:{args.port} (this machine only). Press Ctrl+C to stop.\n")
    sys.stdout.flush()
    uvicorn.run(create_app(checks.Jobs(allow_folders=args.allow_folders)), host=HOST, port=args.port,
                access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
