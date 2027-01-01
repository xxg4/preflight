# Evaluating Agent 3

Two evaluations live here, and they measure different things.

| | what it scores | where |
|---|---|---|
| **`agent3/rag/evaluation.py`** + `agent3/tests/eval_set.json` | a **retriever**: a prose query in, a ranking of articles out | the teammate's, kept, and its numbers stay comparable to his |
| **`agent3/rag/scoring.py`** + `labels/` | **Agent 3**: a state in, `legal_points` and `legal_matches` out | this folder |

The second exists because the first cannot see what Agent 3 now does. Its items are prose; Agent 3's input is a state
object, and its query builder reads a finding's evidence and the founder's answers. So the old set cannot exercise the
three retrieval scopes, the curated legal-basis point, or the per-point builder fallback — and its own labels are
partly derived from the output it scores. `preflight/STATUS.md`, "Evaluating Agent 3", has the full finding.

## The rules

**`MARKING_GUIDE.md` is the authority.** Every marker follows it — model or person — or two markers' numbers cannot be
compared. Read it before writing a label or marking a sample row.

## The order

Every command runs from the repository root, with the project's venv.

1. **Build the worksheets** — the points, and nothing Agent 3 answered with.

   ```bash
   preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/label_worksheet.py \
       agent3/tests/fixtures/states/clean_shop.preflight.json evaluation/agent3/worksheets
   ```

2. **Build the label kit** and label the test repos in a **fresh session**. `LABEL_SESSION_PROMPT.md` is what to
   paste; `scripts/label_kit.py` assembles a folder holding only the law, the guide and the points, and refuses to
   copy anything that names an article Agent 3 returned.

   ```bash
   preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/label_kit.py clean_shop flask_o_shop \
       "C:/Users/user/Documents/pdpl-label-kit"
   ```

   **Build it outside this repository, and outside `SDA`.** The kit for the two test repos was built outside the
   repository so the labelling session couldn't load the project's rules or answers. A session loads the instruction
   files in the folder it opens in and in every folder above it, plus that project's memory and skills, so a kit
   inside the repo would have handed it Agent 3's contract, its three scopes and the curated mapping before it read
   a word of the law. `SDA` is ruled out as well, because it holds four other copies of this project one `cd ..`
   away. `Documents/` has no instruction file at any level above it, no project memory for that path, and no PDPL
   folder beside it.

3. **Review and sign off.** Add what is missing and **remove what does not belong** — a review that can only add is how
   the old set drifted. Put your name in `verified_by`, the date in `signed_off`, and **commit before the first
   scoring run**.

4. **Warm the query cache once**, deliberately. Scoring never calls the model.

   ```bash
   preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/score.py --warm-cache broken_shop
   ```

5. **Score.**

   ```bash
   preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/score.py                # every signed-off repo
   preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/score.py --ablations    # one row per configuration
   ```

6. **Mark the 20-article sample** — only after step 3. The page is
   https://claude.ai/artifact/RLmo2JtadtcH7LscF6mAYw, and it shows no marker another marker's marks. Redraw it with
   `preflight/.venv/Scripts/python.exe evaluation/agent3/scripts/sample.py`; the generator is seeded with the
   index's `chunks_hash`, so the same corpus and output always give the same twenty.

## What runs in pytest

`agent3/tests/test_checklists.py` (offline, over the committed states in `agent3/tests/fixtures/scored/`) and
`agent3/tests/test_scoring.py` (the marking rules themselves). Neither calls a model. Regenerate a scored state only when the
system or the cached queries change. This one runs from `agent3/`:

```bash
../preflight/.venv/Scripts/python.exe -c "import sys; sys.path.insert(0,'.'); import json; from rag.agent3 import run_agent3; from rag.findings import load_json; from rag.scoring import cached_builder; b=cached_builder(); [open(f'tests/fixtures/scored/{n}.agent3.json','w',encoding='utf-8').write(json.dumps(run_agent3(load_json(f'tests/fixtures/states/{n}.preflight.json'), builder=b), ensure_ascii=False, indent=1)+chr(10)) for n in ('broken_shop','clean_shop','flask_o_shop')]"
```

## Reproducibility

Every report carries the settings that made it — embedding model, `index_chunks_hash`, `index_built`, the floor, top-N,
the query model and its settings, all three scopes — plus the labels file's SHA-256 and the ablation flag. The queries
come from `agent3/embeddings/finding_queries.json`, which is gitignored: a scoring run that met an uncached query would
otherwise ask the model, write a new query and change the numbers with no change to the system. `CacheOnlyBuilder`
raises `CacheMiss` instead.

## The files

- `MARKING_GUIDE.md` — right / defensible / wrong, and the four settled cases.
- `LABEL_SESSION_PROMPT.md` — what a fresh labelling session is given, and what it must not do.
- `labels/<repo>.json` — the signed-off labels. `broken_shop.json` is the dev set, written here.
- `worksheets/<repo>.points.{md,json}` — the points, with no output in them.
- `sample/sample.csv` — the twenty rows, and `SEED.txt` for the draw.
- `reports/<timestamp>.{json,md}` — a scoring run and everything needed to reproduce it.
- `benchmarks/` — `embedding_benchmark.{md,csv}` and `query_builder_benchmark.md`, the teammate's own
  measurements, kept as they were. `eval_review.{md,csv}`, the old eval set's review worksheet, was removed on
  2026-09-25 and is at tag `before-cleanup`.
- `scripts/` — the four scripts above. Each puts `agent3/` on the path and imports Agent 3's `rag` from there.
- `EXPERIMENTS.md` — what every embedding, reranker, query-builder and provider experiment measured, and why each
  setting has the value it has. `SUMMARY.md` is the one-page result.

This folder was `agent3/eval/` until 2026-09-25, and its scripts were in `agent3/scripts/`. The labels, the
worksheets, the reports, the sample, `MARKING_GUIDE.md` and `LABEL_SESSION_PROMPT.md` are kept byte for byte:
each report records its labels' SHA-256, and the guide and the prompt are what the labellers were given. So the
paths written inside them are the old ones, relative to `agent3/`: `eval/X` there is `X` in this folder, and
`python -m scripts.X` is `scripts/X.py` here, run as above.
