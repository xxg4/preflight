"""Run Agent 3 over a labelled repo and score what it delivered.

    preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/score.py --warm-cache broken_shop      # once, calls the model, fills the cache
    preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/score.py broken_shop                   # scores; refuses to call the model
    preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/score.py --ablations broken_shop       # the same, once per configuration

Scoring never writes a query. The queries are a model's and are not reproducible -- with the cache
cleared, 7 of 12 came back identical -- so a scoring run that quietly asked for one would change the
numbers with no change to the system. `--warm-cache` is the deliberate, separate step that does ask;
every other run reads `embeddings/finding_queries.json` and fails loudly on a miss.

Embeddings are still fetched, and that is fine: the same text embeds to the same vector, so two runs
of the same cached queries return the same articles.

Every report carries the settings that produced it, the labels file's SHA-256 and the index's chunks
hash, so a number can be traced to the configuration and the labels that made it.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# This script lives in evaluation/agent3/scripts/ (moved from agent3/scripts/ on 2026-09-25). HERE is
# evaluation/agent3/, where its labels, reports, sample and worksheets are; ROOT is agent3/, where rag lives.
HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent.parent / "agent3"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag import retrieve                                                      # noqa: E402
from rag.agent3 import run_agent3                                             # noqa: E402
from rag.config import AGENT3_TOP_PARAGRAPHS                                  # noqa: E402
from rag.findings import load_json                                            # noqa: E402
from rag.query_builder import RuleBasedQueryBuilder, get_builder              # noqa: E402
from rag.scoring import (                                                     # noqa: E402
    LABELS_DIR,
    CacheOnlyBuilder,
    load_labels,
    overall,
    score_state,
)

REPORTS = HERE / "reports"

# Each ablation is one change from the baseline, so a row can be read on its own. The scope rows
# empty the hand lists in place: out_of_scope, is_cross_border and searchable_docs all read these
# module globals when they are called, so nothing else has to know.
ABLATIONS = {
    "baseline": {},
    "rules-only-queries": {"builder": "rules"},
    "top-3": {"top": 3},
    "no-floor": {"minimum": 0.0},
    "no-cross-border-scope": {"empty": ("CROSS_BORDER_DOCS", "CROSS_BORDER_ARTICLES")},
    "no-authority-scope": {"empty": ("AUTHORITY_CHUNKS",)},
    "no-public-entity-scope": {"empty": ("PUBLIC_ENTITY_CHUNKS",)},
}


def appended(state: dict, builder, top: int, minimum: float | None, emptied: tuple[str, ...]) -> dict:
    """run_agent3 under one configuration, with any named scope list emptied for the call."""
    saved = {name: getattr(retrieve, name) for name in emptied}
    for name in emptied:
        setattr(retrieve, name, ())
    try:
        options = {"builder": builder, "top": top}
        if minimum is not None:
            options["minimum"] = minimum
        return run_agent3(state, **options)
    finally:
        for name, value in saved.items():
            setattr(retrieve, name, value)


def run_one(labels: dict, name: str, changes: dict, warm: bool) -> dict:
    inner = RuleBasedQueryBuilder() if changes.get("builder") == "rules" else get_builder()
    builder = inner if warm else CacheOnlyBuilder(inner)
    state = load_json(ROOT / labels["state"])
    result = appended(state, builder, changes.get("top", AGENT3_TOP_PARAGRAPHS),
                      changes.get("minimum"), changes.get("empty", ()))
    report = score_state(result, labels, {"ablation": name, "ablation_changes": changes})
    report["output_points"] = len(result["legal_points"])
    report["output_matches"] = len(result["legal_matches"])
    return report


def as_markdown(reports: list[dict]) -> str:
    """One table per repo, then the pooled row. Strict is right only; lenient adds defensible."""
    lines = ["# Agent 3, scored", "",
             f"Run {datetime.now(timezone.utc).isoformat(timespec='seconds')}. Rules: "
             f"`evaluation/agent3/MARKING_GUIDE.md`. Curated points are not scored; `agent3/tests/test_checklists.py` "
             f"checks them exactly. Cross-reference partners are counted apart from matched "
             f"paragraphs.", ""]
    by_repo: dict[str, list[dict]] = {}
    for report in reports:
        by_repo.setdefault(report["repo"], []).append(report)
    for repo, rows in by_repo.items():
        first = rows[0]
        lines += [f"## {repo} ({first['split']})", "",
                  f"Labels `{first['labels_sha256'][:12]}`, signed off by "
                  f"{', '.join(first['verified_by'])} on {first['signed_off']}.", "",
                  "| run | points | delivered | hit rate | precision | right | defensible | wrong | of which penalty | median first right |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for row in rows:
            m = row["matched_paragraphs"]
            lines.append(
                f"| {row['settings']['ablation']} | {m['points']} | {m['delivered']} | "
                f"{_pc(m['hit_rate_strict'])} / {_pc(m['hit_rate_lenient'])} | "
                f"{_pc(m['precision_strict'])} / {_pc(m['precision_lenient'])} | "
                f"{m['right']} | {m['defensible']} | {m['wrong']} | {m['penalty']} | "
                f"{m['median_first_right'] if m['median_first_right'] else '--'} |")
        partners = first["cross_reference_partners"]
        lines += ["", f"Cross-reference partners, baseline: {partners['delivered']} delivered, "
                      f"{partners['right']} right, {partners['defensible']} defensible, "
                      f"{partners['wrong']} wrong ({partners['penalty']} penalty).",
                  "", f"Points with no right article: "
                      f"{', '.join(first['matched_paragraphs']['points_with_no_right_article']) or 'none'}.",
                  ""]
    baseline = [r for r in reports if r["settings"]["ablation"] == "baseline"]
    if len(baseline) > 1:
        pooled = overall(baseline)
        lines += ["## Overall, baseline, every repo pooled", "",
                  f"- {pooled['points']} points, {pooled['delivered']} articles delivered",
                  f"- hit rate {_pc(pooled['hit_rate_strict'])} strict, "
                  f"{_pc(pooled['hit_rate_lenient'])} lenient",
                  f"- precision {_pc(pooled['precision_strict'])} strict, "
                  f"{_pc(pooled['precision_lenient'])} lenient",
                  f"- {pooled['right']} right, {pooled['defensible']} defensible, "
                  f"{pooled['wrong']} wrong, of which {pooled['penalty']} are penalty articles", ""]
    return "\n".join(lines)


def _pc(value: float | None) -> str:
    return "--" if value is None else f"{value:.0%}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repos", nargs="*", help="labels to score, by name (default: every signed-off one)")
    parser.add_argument("--ablations", action="store_true", help="run every configuration, not just the baseline")
    parser.add_argument("--warm-cache", action="store_true",
                        help="let the model write queries. Do this once, deliberately, not while scoring.")
    parser.add_argument("--out", default=str(REPORTS), help="where to write the report")
    args = parser.parse_args(argv)

    names = args.repos or sorted(path.stem for path in LABELS_DIR.glob("*.json"))
    if not names:
        raise SystemExit(f"no labels in {LABELS_DIR}. Label a repo first: see evaluation/agent3/MARKING_GUIDE.md.")

    reports = []
    for name in names:
        labels = load_labels(LABELS_DIR / f"{name}.json")
        for ablation, changes in (ABLATIONS if args.ablations else {"baseline": {}}).items():
            print(f"  {name}: {ablation}", flush=True)
            reports.append(run_one(labels, ablation, changes, args.warm_cache))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (out / f"{stamp}.json").write_text(json.dumps(reports, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8")
    markdown = as_markdown(reports)
    (out / f"{stamp}.md").write_text(markdown + "\n", encoding="utf-8")
    print()
    print(markdown)
    print(f"\nwritten to {out / (stamp + '.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
