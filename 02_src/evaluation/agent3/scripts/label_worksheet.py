"""Write the worksheet a marker labels a repo from: the points, and nothing Agent 3 answered with.

    preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/label_worksheet.py agent3/tests/fixtures/states/clean_shop.preflight.json evaluation/agent3/worksheets

A label is only independent if it was written without seeing what the system returned. The old
evaluation set failed that: 33 of its 141 articles were added during a review that displayed the
pipeline's own output, ranks and scores, and 27 of those were added *because* the system had
returned them. Nothing was ever removed. That can only raise recall.

So this writes the input side alone. `build_findings` is deterministic Python -- no model call, no
retrieval -- so the points here are exactly the ones Agent 3 will answer, while no article, query,
rank or score appears anywhere in the output. A marker reads the evidence, the founder's answers and
`data/chunks.jsonl`, and writes down which articles apply.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# This script lives in evaluation/agent3/scripts/ (moved from agent3/scripts/ on 2026-09-25). HERE is
# evaluation/agent3/, where its labels, reports, sample and worksheets are; ROOT is agent3/, where rag lives.
HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent.parent / "agent3"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag import pointers as refs                                            # noqa: E402
from rag.findings import build_findings, load_json                          # noqa: E402

BANNED = ("legal_points", "legal_matches", "legal_unmatched", "legal_definitions", "legal_retrieval")


# Every field an item carries, beyond the ones the line itself shows. A marker who cannot see
# auth_required reads silence as ambiguity and writes a premise the state contradicts; that happened
# on four of the first round's 21 points, so the worksheet now carries the whole item.
EXTRA_FIELDS = ("confidence", "auth_required", "fields_accepted", "purpose_guess",
                "data_leaves_country", "implication", "kind", "found", "searched_for")


def resolved_evidence(state: dict, finding) -> list[dict]:
    """Each pointer this point rests on, with every field the item carries, for a marker to read."""
    shown = []
    for pointer in finding.evidence_pointers:
        try:
            item = refs.resolve(state, pointer)
        except refs.DanglingPointer as error:
            shown.append({"pointer": pointer, "problem": str(error)})
            continue
        if isinstance(item, dict):
            named = next((item[field] for field in ("field", "package", "route", "signal")
                          if item.get(field)), "")
            entry = {"pointer": pointer, "what": str(named),
                     "where": f"{item.get('source')}:{item.get('line')}" if item.get("line") else "",
                     "snippet": item.get("snippet", ""),
                     "category": item.get("category", "")}
            # regions is spelled out even when empty: [] means the line names no region, which is
            # an answer about the line and not a gap (E6), and rendering nothing hides that.
            if "regions" in item:
                entry["regions"] = item["regions"]
                entry["regions_meaning"] = ("the line names no region -- an answer about the line, "
                                            "not missing information") if not item["regions"] else ""
            for field in EXTRA_FIELDS:
                if field in item:
                    entry[field] = item[field]
            shown.append(entry)
        else:
            shown.append({"pointer": pointer, "what": pointer.get("key", "")})
    return shown


def worksheet(state: dict, repo: str) -> dict:
    """Every point Agent 3 will answer, with what it rests on. No articles, no queries, no scores."""
    points = []
    for finding in build_findings(state):
        points.append({
            "finding_ref": finding.finding_ref,
            "kind": finding.kind,
            "topic": finding.topic,
            "evidence": resolved_evidence(state, finding),
            "founder_answers": [{"question": answer.get("question", ""),
                                 "answer": answer.get("answer", ""),
                                 "value": answer.get("value", "")}
                                for answer in finding.answers],
            "right": [],            # the marker fills these in: {doc, article, paragraph?, why}
            "defensible": [],
            "notes": "",
        })
    return {
        "about": "Points to label. Written from a state Agents 1 and 2 produced, with nothing "
                 "Agent 3 returned. Fill in 'right' and 'defensible' per evaluation/agent3/MARKING_GUIDE.md, "
                 "giving a reason for every entry. Do not add an article because a system returned "
                 "it: that is the mistake this replaces.",
        "how_the_repo_was_read": read_coverage(state),
        "repo": repo,
        "split": "",                # dev or test, set when the labels are signed off
        "state": "",                # the state file these points came from
        "verified_by": [],          # who signed these labels off, by name
        "signed_off": "",           # the date they did
        "points": points,
    }


def read_coverage(state: dict) -> dict:
    """What the scan could read at all, so absence is not mistaken for a clean result.

    A marker who cannot see scan_status cannot tell "none found" from "not read", which is the
    distinction the whole contract keeps open (C6, and the Agent 4 notes in EXPECTED.md).
    """
    consent = state.get("consent_signals", {})
    return {
        "languages": state.get("repo", {}).get("languages", []),
        "files_scanned": state.get("repo", {}).get("files_scanned"),
        "tools": state.get("scan_status", {}).get("tools", {}),
        "skipped": state.get("scan_status", {}).get("skipped", []),
        "unknowns": state.get("unknowns", []),
        "question_status": state.get("question_status", {}),
        "consent_found": consent.get("found"),
        "consent_terms_searched": len(consent.get("searched_for", [])),
        "label_basis": state.get("label_basis", {}),
        "note": ("auth_required false means no access control Agent 1 recognised -- a custom "
                 "decorator, a before_request hook or a gateway all read as false. "
                 "data_leaves_country is the model's judgement about a vendor, not a finding "
                 "(label_basis says so). A question not asked may mean its trigger did not hold, "
                 "or that the five-question limit cut it."),
    }


def as_markdown(sheet: dict) -> str:
    """The same worksheet to read rather than to edit."""
    read = sheet["how_the_repo_was_read"]
    lines = [f"# Points to label: {sheet['repo']}", "",
             f"{len(sheet['points'])} points. Rules: `evaluation/agent3/MARKING_GUIDE.md`. The articles are in "
             f"`data/chunks.jsonl`.", "",
             "## How much of the repo was read", "",
             f"- languages: {', '.join(read['languages']) or 'none named'} - "
             f"{read['files_scanned']} files scanned",
             "- every tool's coverage: " + ", ".join(f"{k} {v}" for k, v in read["tools"].items()),
             f"- files the scan could not fully read: {read['skipped'] or 'none'}",
             f"- consent evidence found: {read['consent_found']} "
             f"(after searching for {read['consent_terms_searched']} terms)",
             f"- what code cannot show (`unknowns`): {', '.join(read['unknowns']) or 'none'}",
             "- which questions were asked: " + ", ".join(f"{k} {v}" for k, v in read["question_status"].items()),
             "", f"> {read['note']}", ""]
    for number, point in enumerate(sheet["points"], start=1):
        lines += [f"## {number}. {point['finding_ref']}", "",
                  f"- kind: `{point['kind']}` · topic: `{point['topic']}`", "", "**Rests on**", ""]
        for item in point["evidence"]:
            where = item.get("where") or item.get("what")
            snippet = f" - `{item['snippet']}`" if item.get("snippet") else ""
            lines.append(f"- {item.get('what', '')} {where}{snippet}".rstrip())
            for field in ("category", "confidence", "auth_required", "fields_accepted",
                          "purpose_guess", "data_leaves_country", "kind", "implication",
                          "found", "searched_for"):
                if field in item and item[field] != "":
                    value = item[field]
                    if field == "searched_for":
                        value = f"{len(value)} terms"
                    lines.append(f"    - {field}: `{value}`")
            if "regions" in item:
                lines.append(f"    - regions: `{item['regions']}`"
                             + (f" - {item['regions_meaning']}" if item.get("regions_meaning") else ""))
        if point["founder_answers"]:
            lines += ["", "**The founder answered**", ""]
            for answer in point["founder_answers"]:
                lines.append(f"- {answer['question']} → **{answer['value'] or answer['answer']}**"
                             + (f" ({answer['answer']})" if answer["value"] else ""))
        lines += ["", "| mark | doc | article | paragraph | why |", "|---|---|---|---|---|",
                  "| right |  |  |  |  |", "| defensible |  |  |  |  |", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("state", help="a .preflight.json state Agents 1 and 2 wrote")
    parser.add_argument("out", nargs="?", default=str(HERE / "worksheets"),
                        help="the folder to write into")
    args = parser.parse_args(argv)

    state = load_json(args.state)
    present = [key for key in BANNED if key in state]
    if present:
        raise SystemExit(f"{args.state} already carries {', '.join(present)}. A worksheet is made "
                         f"from the state Agents 1 and 2 wrote, never from Agent 3's answer.")

    repo = Path(state["repo"]["path"]).name
    sheet = worksheet(state, repo)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{repo}.points.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")
    (out / f"{repo}.points.md").write_text(as_markdown(sheet) + "\n", encoding="utf-8")
    print(f"{len(sheet['points'])} point(s) from {repo} -> {out / (repo + '.points.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
