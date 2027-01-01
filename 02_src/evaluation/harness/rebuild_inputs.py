"""The fourth measurement's inputs: each saved Agent 3 state, its evidence rebuilt by today's code, its search held as
it was recorded. Hand-run; calls no model.

    preflight/.venv/Scripts/python.exe evaluation/harness/rebuild_inputs.py [--flask-o-shop CLONE]

Why (2026-09-23). Every earlier measurement started from agent3/tests/fixtures/scored/, which has not changed since
7a989d8, so no Agent 3 change made after it ever reached those runs -- not the consent answers on the consent point,
not the consent lines on a consent-basis point, and not the purpose on the legal-basis point that fix 4 adds.
Regenerating Agent 3 in full would re-write its queries, which a model writes and which do not reproduce (7 of 12 at
temperature 0), so every difference in the runs would be confounded with a new search. Instead each point keeps its
queries and matches and gets the evidence today's code builds for it: ``build_findings`` and ``point_for`` for a
searched point, ``curated_basis`` for the legal-basis point, none of which searches. A saved point today's code would
not build, or a point it would build that was never searched, stops the rebuild: that needs a real Agent 3 run.

Agent 1 is checked, not rebuilt. Today's scan of each repo must read what the saved state holds -- every field,
package, route, consent line, storage hint and skipped file, labels aside, since a model sets those -- and Agent 2's
questions must come out the same, or the rebuild stops. The two fixture repos are in test_repos/; Flask-O-shop is a
clone at fd4d255f, passed with --flask-o-shop, and without one its scan is not checked and the report says so.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from pathlib import Path

# This file lives in evaluation/harness/, beside the runs and keys it reads (moved from preflight/eval/ on
# 2026-09-25). PROJECT is preflight/, where the agents live.
EVALUATION = Path(__file__).resolve().parent.parent
PROJECT = EVALUATION.parent / "preflight"
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(PROJECT / "tests"))
sys.path.insert(0, str(EVALUATION))

from clarify.agent import generate_questions               # noqa: E402
from judge_helpers import load_state                       # noqa: E402  (also puts agent3/ on the path, via judge)
from scanner.agent import scan_repo                        # noqa: E402

from rag.agent3 import curated_basis, point_for, validate  # noqa: E402
from rag.findings import build_findings, legal_basis_of    # noqa: E402
from rag.retrieve import out_of_scope                      # noqa: E402

REPOS = ("broken_shop", "clean_shop", "flask_o_shop")
FOLDERS = {"broken_shop": PROJECT / "test_repos" / "broken_shop", "clean_shop": PROJECT / "test_repos" / "clean_shop"}
OUT = EVALUATION / "inputs" / "fourth"

AGENT_1_KEYS = ("personal_data_fields", "third_party_sdks", "collection_endpoints", "consent_signals",
                "storage_hints", "unknowns")
LABELS = ("category", "data_leaves_country", "implication")


def unlabelled(value):
    """A scan's findings without the three fields a model sets."""
    if isinstance(value, list):
        return [unlabelled(item) for item in value]
    if isinstance(value, dict):
        return {key: unlabelled(item) for key, item in value.items() if key not in LABELS}
    return value


def check_scan(name: str, saved: dict, folder: Path) -> list[str]:
    """What today's Agent 1 and Agent 2 read differently from the saved state, or [] when they agree."""
    assert "OPENAI_API_KEY" not in os.environ, "unset OPENAI_API_KEY: the check compares no labels"
    scanned = scan_repo(str(folder))
    differences = [key for key in AGENT_1_KEYS if unlabelled(scanned[key]) != unlabelled(saved[key])]
    tools = {key: status for key, status in scanned["scan_status"]["tools"].items() if key != "interpret"}
    if tools != {key: status for key, status in saved["scan_status"]["tools"].items() if key != "interpret"}:
        differences.append("scan_status.tools")
    if scanned["scan_status"]["skipped"] != saved["scan_status"]["skipped"]:
        differences.append("scan_status.skipped")
    if not differences:
        scanned = {**scanned, **{key: saved[key] for key in LABELS_OWNERS if key in saved}}
        asked = generate_questions(scanned)
        if (asked["questions"], asked["question_status"]) != (saved["questions"], saved["question_status"]):
            differences.append("questions")
    return differences


# The keys whose labels a model set, carried over from the saved state before Agent 2 is asked, so its question text
# reads the same labels it read the first time.
LABELS_OWNERS = ("personal_data_fields", "third_party_sdks", "storage_hints", "scan_status")


def rebuild(saved: dict) -> tuple[dict, list[str]]:
    """The saved state with every point's evidence as today's code builds it, and a line for each point that moved."""
    base = {key: value for key, value in saved.items() if not key.startswith("legal_")}
    findings = {finding.finding_ref: finding for finding in build_findings(base)}
    basis, _ = legal_basis_of(base)
    curated, _ = curated_basis(base, out_of_scope(basis))
    rebuilt, moved = copy.deepcopy(saved), []
    for point in rebuilt["legal_points"]:
        if point["query_builder"] == "curated":
            assert curated and curated["finding_ref"] == point["finding_ref"], point["finding_ref"]
            evidence = curated["evidence"]
        else:
            assert point["finding_ref"] in findings, f"today's code builds no {point['finding_ref']!r}"
            evidence = point_for(findings[point["finding_ref"]], point["queries"], point["query_builder"])["evidence"]
        if evidence != point["evidence"]:
            added = [pointer for pointer in evidence if pointer not in point["evidence"]]
            removed = [pointer for pointer in point["evidence"] if pointer not in evidence]
            moved.append(f"{point['finding_ref']}: +{len(added)} {sorted({describe(p) for p in added})}"
                         + (f" -{len(removed)} {sorted({describe(p) for p in removed})}" if removed else ""))
            point["evidence"] = evidence
    searched = {point["finding_ref"] for point in rebuilt["legal_points"]} | set(rebuilt["legal_unmatched"])
    never = [ref for ref in findings if ref not in searched]
    assert not never, f"today's code would build points that were never searched: {never}"
    return validate(rebuilt), moved


def describe(pointer: dict) -> str:
    return pointer.get("part_id") or pointer.get("key", "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild the fourth measurement's inputs from the saved states.")
    parser.add_argument("--flask-o-shop", type=Path, help="a clone of diwash007/Flask-O-shop at fd4d255f, to check")
    args = parser.parse_args(argv)
    folders = dict(FOLDERS, **({"flask_o_shop": args.flask_o_shop} if args.flask_o_shop else {}))
    OUT.mkdir(parents=True, exist_ok=True)
    for name in REPOS:
        saved = load_state(name)
        if name in folders:
            differences = check_scan(name, saved, folders[name])
            assert not differences, f"{name}: today's scan reads differently: {differences}"
            print(f"{name}: today's Agents 1 and 2 read exactly what the saved state holds (labels aside)")
        else:
            print(f"{name}: scan NOT checked -- no clone given")
        rebuilt, moved = rebuild(saved)
        (OUT / f"{name}.agent3.json").write_text(json.dumps(rebuilt, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8")
        print(f"   {len(moved)} point(s) whose evidence moved:")
        for line in moved:
            print(f"     {line}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
