"""Assemble the folder a fresh labelling session is given, and nothing else.

    preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/label_kit.py clean_shop flask_o_shop ../label-kit

The point of a fresh session is that it has never seen what Agent 3 returned. Telling it "the repo
is there, but do not read tests/fixtures/scored/" is weaker than not giving it the repo: it only has
to slip once. So this copies out a self-contained folder with four kinds of file and no others, and
refuses to copy anything that names an article Agent 3 delivered.

What goes in:

    chunks.jsonl            the three documents, every article and paragraph
    MARKING_GUIDE.md        the rules, identical to the one every other marker uses
    <repo>.points.md        the points, their evidence and the founder's answers
    <repo>.points.json      the same, to fill in
    PROMPT.md              what to paste into the fresh session

What must never go in: any appended state, any report, STATUS.md, EXPECTED.md, this repo's git
history, or the labels of another repo.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

# This script lives in evaluation/agent3/scripts/ (moved from agent3/scripts/ on 2026-09-25). HERE is
# evaluation/agent3/, where its labels, reports, sample and worksheets are; ROOT is agent3/, where rag lives.
HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent.parent / "agent3"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WORKSHEETS = HERE / "worksheets"
NL = chr(10)
FORBIDDEN_MARKERS = ("legal_matches", "legal_retrieval", "relevance_score", "found_by")


def check_clean(path: Path) -> None:
    """Refuse a file that carries any of Agent 3's answer, however it got there."""
    text = path.read_text(encoding="utf-8")
    found = [marker for marker in FORBIDDEN_MARKERS if marker in text]
    if found:
        raise SystemExit(f"{path} names {', '.join(found)}: it carries output and cannot go in a "
                         f"label kit.")


def session_prompt() -> str:
    """Only what the fresh session is meant to read.

    evaluation/agent3/LABEL_SESSION_PROMPT.md opens with instructions for the person building the kit -- where to
    run it, why a fresh session, what order to do things in. That half names this repo's paths and
    tells the story of the contaminated set. It is not for the session, and a session that read it
    would start by knowing things about the system it is supposed to know nothing about. The file
    marks the boundary with a rule, and only what follows is copied.
    """
    text = (HERE / "LABEL_SESSION_PROMPT.md").read_text(encoding="utf-8")
    parts = text.split(NL + "---" + NL, 1)
    if len(parts) != 2:
        raise SystemExit("evaluation/agent3/LABEL_SESSION_PROMPT.md has no '---' rule, so the half meant for the "
                         "session cannot be told from the half meant for you.")
    return parts[1].lstrip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repos", nargs="+", help="the repos to label, by worksheet name")
    parser.add_argument("out", help="the folder to build (it must not already exist)")
    args = parser.parse_args(argv)

    out = Path(args.out)
    if out.exists():
        raise SystemExit(f"{out} already exists. Build the kit somewhere fresh, so nothing from a "
                         f"previous round is left in it.")
    out.mkdir(parents=True)

    shutil.copy2(ROOT / "data" / "chunks.jsonl", out / "chunks.jsonl")
    shutil.copy2(HERE / "MARKING_GUIDE.md", out / "MARKING_GUIDE.md")
    (out / "PROMPT.md").write_text(session_prompt(), encoding="utf-8")

    for repo in args.repos:
        for suffix in (".points.md", ".points.json"):
            source = WORKSHEETS / f"{repo}{suffix}"
            if not source.is_file():
                raise SystemExit(f"{source} is missing. Build it first:\n"
                                 f"  preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/label_kit.py --help\n"
                                 f"  preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/label_worksheet.py "
                                 f"agent3/tests/fixtures/states/{repo}.preflight.json evaluation/agent3/worksheets")
            check_clean(source)
            shutil.copy2(source, out / f"{repo}{suffix}")

    articles = len({(json.loads(line)["doc"], json.loads(line)["article"])
                    for line in (out / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()})
    print(f"{out}: {len(list(out.iterdir()))} files, {articles} articles, "
          f"{len(args.repos)} repo(s) to label")
    print("Nothing in it names an article Agent 3 returned. Open a fresh session in that folder "
          "and paste PROMPT.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
