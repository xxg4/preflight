"""The hand-run live check of the re-search loop. Never run by pytest.

    preflight/.venv/Scripts/python.exe evaluation/harness/check_live_research.py

It runs Agent 4 for real -- the gate and the loop both call gpt-5.6-luna, and the loop's queries are embedded and
searched against the real index -- over the three saved states, and reports what the loop was worth:

- points retried, points rescued and attempts spent, per repo;
- **every article a rescue added, marked right, defensible or wrong against the signed Agent 3 labels** at tag
  ``labels-signed``. A loop that rescues points by adding wrong articles is worse than no loop, and this is the
  number that shows it;
- the answer key's two re-search predictions, checked as predictions;
- anything the loop refused, and any verdict a re-search offered that was not applied.

It needs OPENAI_API_KEY and the union venv C4' describes: preflight's four packages plus agent3's three. It costs
real requests -- one per point for the gate, plus one query and one gate call per attempt -- so it is run by hand,
like preflight/tests/check_live_labels.py, and never under pytest.
"""

import json
import sys
from pathlib import Path

# This file lives in evaluation/harness/ (moved from preflight/tests/ on 2026-09-25). PROJECT is preflight/.
EVALUATION = Path(__file__).resolve().parent.parent
REPO = EVALUATION.parent
PROJECT = REPO / "preflight"
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(PROJECT / "tests"))

from judge import agent                                    # noqa: E402
from judge_helpers import answer_key, load_state           # noqa: E402

LABELS = EVALUATION / "agent3" / "labels"
SAVE_TO = EVALUATION / "live"
REPOS = ("broken_shop", "clean_shop", "flask_o_shop")


def marks(name: str) -> dict[str, dict[tuple, str]]:
    """{finding_ref: {(doc, article, paragraph): right | defensible}} from the signed labels."""
    labels = json.loads((LABELS / f"{name}.json").read_text(encoding="utf-8"))
    found = {}
    for point in labels["points"]:
        by_citation = {}
        for mark in ("right", "defensible"):
            for entry in point.get(mark, []) or []:
                by_citation[(entry["doc"], entry["article"], entry.get("paragraph"))] = mark
        found[point["finding_ref"]] = by_citation
    return found


def mark_of(by_citation: dict, citation: dict) -> str:
    """A label matches on the paragraph, or on the article when the label named no paragraph."""
    exact = (citation["doc"], citation["article"], citation.get("paragraph"))
    whole = (citation["doc"], citation["article"], None)
    return by_citation.get(exact) or by_citation.get(whole) or "wrong"


def run(name: str) -> dict:
    state = agent.run_judge(load_state(name))
    # The saved state is the record: the queries are a model's and do not reproduce, so everything the loop found is
    # written down and stage 6 scores it from here rather than by searching again (Agent 3's rule, inherited).
    SAVE_TO.mkdir(parents=True, exist_ok=True)
    (SAVE_TO / f"{name}.agent4.json").write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    labelled = marks(name)
    findings = {finding["finding_ref"]: finding for finding in state["findings"]}
    added = []
    for finding in state["findings"]:
        if not (finding["searched_again"] and finding["articles"]):
            continue
        for article in finding["articles"]:
            added.append({"finding_ref": finding["finding_ref"], "display": article["display"],
                          "mark": mark_of(labelled.get(finding["finding_ref"], {}), article["citation"])})
    return {"state": state, "added": added, "findings": findings}


def report() -> int:
    key = answer_key()["repos"]
    predicted = {(name, point["finding_ref"]): point for name in REPOS
                 for point in key[name]["points"] if point.get("expected_to_empty")}
    totals = {"retried": 0, "rescued": 0, "attempts": 0, "right": 0, "defensible": 0, "wrong": 0}

    for name in REPOS:
        out = run(name)
        state, added = out["state"], out["added"]
        counted = state["judge_status"]["searches"]
        print(f"\n{'=' * 26} {name} {'=' * 26}")
        emptied = [f["finding_ref"] for f in state["findings"] if f["searched_again"]]
        print(f"  points retried {counted['points_retried']} | rescued {counted['points_rescued']} | "
              f"attempts {counted['attempts']} | saved to evaluation/live/{name}.agent4.json")
        print(f"  the gate emptied: {', '.join(ref[:46] for ref in emptied) or 'nothing'}")
        for key_name in ("retried", "rescued", "attempts"):
            totals[key_name] += counted[f"points_{key_name}"] if key_name != "attempts" else counted["attempts"]

        for record in state["judge_searches"]:
            head = f"  · {record['finding_ref'][:54]} attempt {record['attempt']}"
            if record["refused"]:
                print(f"{head}  REFUSED: {record['refused']}")
                continue
            print(f"{head}  {len(record['matches'])} new, {len(record['repeated'])} repeated, "
                  f"{len(record['kept'])} kept")
            print(f"      query: {record['query'][:110]}")
            if record.get("verdict_offered") and record["verdict_offered"] != "unclear":
                print(f"      NOT APPLIED: the re-search offered {record['verdict_offered']!r}")

        for entry in added:
            totals[entry["mark"]] += 1
            print(f"      + {entry['mark'].upper():10} {entry['display']}  ({entry['finding_ref'][:44]})")

        for (repo, ref), point in predicted.items():
            if repo != name:
                continue
            finding = out["findings"].get(ref, {})
            emptied = bool(finding.get("searched_again"))
            rescued = bool(finding.get("searched_again") and finding.get("articles"))
            print(f"  ▸ prediction, {ref[:46]}: emptied={emptied}, rescued={rescued}")
            print(f"      key expected: {point.get('rescue_expectation', '')[:110]}")
            if not emptied:
                kept = ", ".join(article["display"] for article in finding.get("articles", []))
                print(f"      it did not empty: the gate kept {kept or 'nothing'}")
            if (finding.get("verdict"), finding.get("severity")) != (point["verdict"], point["severity"]):
                print(f"      ** verdict/severity moved: key says {point['verdict']}/{point['severity']}, "
                      f"run gave {finding.get('verdict')}/{finding.get('severity')}")

    print(f"\n{'=' * 26} pooled {'=' * 26}")
    print(f"  points retried {totals['retried']} | rescued {totals['rescued']} | attempts {totals['attempts']}")
    print(f"  articles added: {totals['right']} right, {totals['defensible']} defensible, {totals['wrong']} wrong")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(report())
