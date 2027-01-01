"""Draw the hand-marking sample: 20 delivered articles, chosen by a rule rather than by a person.

    preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/sample.py      # writes evaluation/agent3/sample/sample.csv and sample.md

Neither marker picks the rows. The generator is seeded with the index's `chunks_hash`, so the same
corpus and the same output always give the same 20, and re-running it cannot quietly fish for a
flattering set. Rows are stratified -- across repos, across ranks, with slots kept for a curated
match and a cross-reference -- then shuffled, because marking down a ranked list invites "the first
few must be right".

**Mark this only after the test repos' labels are signed off.** It shows real delivered articles for
those repos, and reading it first would put them in front of the person signing the labels.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path

# This script lives in evaluation/agent3/scripts/ (moved from agent3/scripts/ on 2026-09-25). HERE is
# evaluation/agent3/, where its labels, reports, sample and worksheets are; ROOT is agent3/, where rag lives.
HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent.parent / "agent3"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCORED = ROOT / "tests" / "fixtures" / "scored"
OUT = HERE / "sample"
# 16 retrieved plus 2 curated and 2 cross-references, 20 in all. broken_shop gets one more than
# the others because it is the dev repo, where a disagreement is cheapest to act on.
REPOS = {"broken_shop": 6, "clean_shop": 5, "flask_o_shop": 5}
CURATED_SLOTS, PARTNER_SLOTS = 2, 2

COLUMNS = ["sample_id", "repo", "finding_ref", "evidence", "founder_answer", "citation", "title",
           "lead_in", "text", "source", "rank", "mark", "reason"]


def founder_answers(state: dict, finding_ref: str) -> str:
    """What the founder said that this point rests on, so a marker judges on the same facts."""
    point = next((p for p in state["legal_points"] if p["finding_ref"] == finding_ref), None)
    if not point:
        return ""
    said = []
    for pointer in point["evidence"]:
        if pointer.get("key") != "answers":
            continue
        answer = state["answers"][pointer["index"]]
        part = next((p for p in answer["parts"] if p["part_id"] == pointer["part_id"]), {})
        words = ", ".join(w for w in (part.get("choice"), part.get("text")) if w)
        said.append(f"{answer['question_id']} ({pointer['part_id']}): {words or part.get('status')}")
    return " | ".join(said)


def evidence_line(state: dict, finding_ref: str) -> str:
    point = next((p for p in state["legal_points"] if p["finding_ref"] == finding_ref), None)
    if not point:
        return ""
    from rag import pointers as refs

    shown = []
    for pointer in point["evidence"]:
        if pointer.get("key") == "answers":
            continue
        try:
            item = refs.resolve(state, pointer)
        except refs.DanglingPointer:
            continue
        named = next((item[f] for f in ("field", "package", "route", "signal") if item.get(f)), "")
        where = f"{item.get('source')}:{item.get('line')}" if item.get("line") else pointer["key"]
        shown.append(f"{named} — {where}")
    return " | ".join(shown)


def rows_for(repo: str, state: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Every markable row, split into retrieved, curated and cross-reference."""
    curated_refs = {p["finding_ref"] for p in state["legal_points"] if p["query_builder"] == "curated"}
    retrieved, curated, partners = [], [], []
    for match in state["legal_matches"]:
        base = {"repo": repo, "finding_ref": match["finding_ref"],
                "evidence": evidence_line(state, match["finding_ref"]),
                "founder_answer": founder_answers(state, match["finding_ref"]),
                "citation": match["display"], "title": match["title"],
                "lead_in": match["lead_in"], "text": match["text"], "rank": match["rank"]}
        (curated if match["finding_ref"] in curated_refs else retrieved).append(
            {**base, "source": "curated" if match["finding_ref"] in curated_refs else "retrieved"})
        for partner in match["related"]:
            for paragraph in partner["paragraphs"]:
                number = paragraph["paragraph"]
                partners.append({**base, "source": "cross_ref", "rank": "",
                                 "citation": partner["display"] + (f"({number})" if number is not None else ""),
                                 "title": partner["title"], "lead_in": "", "text": paragraph["text"]})
    return retrieved, curated, partners


def distinct(rows: list[dict]) -> list[dict]:
    """One row per (repo, point, citation, source): the same article twice is one thing to mark."""
    seen, kept = set(), []
    for row in rows:
        key = (row["repo"], row["finding_ref"], row["citation"], row["source"])
        if key not in seen:
            seen.add(key)
            kept.append(row)
    return kept


def spread(rng: random.Random, rows: list[dict], wanted: int) -> list[dict]:
    """`wanted` rows spread across the ranks, so the sample is not all rank 1 or all rank 5."""
    by_rank: dict[object, list[dict]] = {}
    for row in rows:
        by_rank.setdefault(row["rank"], []).append(row)
    for bucket in by_rank.values():
        rng.shuffle(bucket)
    ranks, taken = sorted(by_rank, key=str), []
    while len(taken) < wanted and any(by_rank.values()):
        for rank in ranks:
            if by_rank[rank] and len(taken) < wanted:
                taken.append(by_rank[rank].pop())
    return taken


def draw(seed: str) -> list[dict]:
    rng = random.Random(seed)
    chosen: list[dict] = []
    all_curated, all_partners = [], []
    for repo, wanted in REPOS.items():
        path = SCORED / f"{repo}.agent3.json"
        if not path.is_file():
            raise SystemExit(f"{path} is missing; build the scored states first.")
        state = json.loads(path.read_text(encoding="utf-8"))
        retrieved, curated, partners = rows_for(repo, state)
        all_curated += distinct(curated)
        all_partners += distinct(partners)
        picked = spread(rng, distinct(retrieved), wanted)
        if len(picked) < wanted:
            raise SystemExit(f"{repo}: only {len(picked)} distinct retrieved articles, wanted {wanted}")
        chosen += picked
    chosen += rng.sample(all_curated, CURATED_SLOTS)
    chosen += rng.sample(all_partners, PARTNER_SLOTS)
    rng.shuffle(chosen)
    return [{**row, "sample_id": f"S{n:02d}", "mark": "", "reason": ""}
            for n, row in enumerate(chosen, start=1)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args(argv)

    state = json.loads((SCORED / "broken_shop.agent3.json").read_text(encoding="utf-8"))
    seed = state["legal_retrieval"]["index_chunks_hash"]
    rows = draw(seed)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "sample.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows({column: row.get(column, "") for column in COLUMNS} for row in rows)
    (out / "SEED.txt").write_text(
        f"Seeded with the index chunks_hash, so the same corpus and output always draw the same "
        f"20 rows.\nchunks_hash: {seed}\nrows: {len(rows)}\n", encoding="utf-8")
    print(f"{len(rows)} rows -> {out / 'sample.csv'} (seed {seed[:16]}…)")
    for row in rows:
        print(f"  {row['sample_id']}  {row['repo']:<13} {row['source']:<9} {row['citation']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
