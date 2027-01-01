# What was tried, and why Agent 3 runs what it runs

Agent 3 was built by trying several embedding models, query builders, document texts and rerankers
and keeping the best. The code those experiments needed has been removed from the tree, because
nothing on the live path imported it. **All of it is at the tag `agent3-experiments`**, one step
away: `git show agent3-experiments:agent3/scripts/benchmark_embeddings.py`, and so on. The raw
numbers are still in `benchmarks/`, beside this file. This file is the summary, so the choices can be defended without
reading the code that made them.

Read it with `evaluation/openrouter_evaluation.md`, which does the same job for Agent 1's provider.

## The evaluation set

`agent3/tests/eval_set.json`: **48 findings, 34 dev and 14 test, with 141 expected articles between
them**, written the way an agent would send them. Scoring is at article level — paragraphs of one
article count once, at their best rank — by `agent3/rag/evaluation.py`, which survives the cleanup.

`found@5` is the headline: how many expected articles appear in the top five, summed over the
queries. Precision is capped by how many articles a query expects, so compare models with each
other, not against 1.0.

## What runs today

| | |
|---|---|
| Embedding | `text-embedding-3-large`, 3072-d, OpenAI |
| Query builder | `gpt-5.6-luna` writes each point's queries, templates as the fallback |
| Document text | `header+paragraph` |
| Retrieval | FAISS `IndexFlatIP` (cosine) + BM25, merged by reciprocal rank fusion, k=60 |
| Kept per point | 5 paragraphs |
| Reranker | none |

## 1. Embedding model

Eight were registered: `text-embedding-3-large`, `voyage-3-large`, `voyage-law-2`,
`kanon-2-embedder` (Isaacus), `bge-m3`, `e5-large-v2`, `qwen3-embedding-0.6b` and
`legal-bert-base`. **`text-embedding-3-large` was chosen.**

Full pipeline, as the teammate's project overview recorded it (its measurements are copied word for word at the end
of this file, because the overview itself was removed as out of date on 2026-09-25):

| | search alone | full pipeline |
|---|---:|---:|
| Expected articles found, dev (34 findings) | 78/103 | **91/103** |
| Expected articles found, test (14 findings) | 29/38 | **36/38** |
| A relevant article in the top 5 | 94% | **97% dev, 100% test** |
| First relevant article (MRR) | 0.80 | 0.76 dev, 0.84 test |

48 findings in 34 seconds end to end, about 0.7 s each. `kanon-2-embedder` reaches **96/103 dev
and 35/38 test** — better by five on dev, worse by one on test — so the two are close and the
choice of OpenAI was the user's, for one provider and one key across the whole project.

**Be careful what you claim here.** `benchmarks/embedding_benchmark.md` and its CSV, as committed, hold
scored rows for **`kanon-2-embedder` only**, and say so: *"Only this model could be scored, so
there is nothing to compare it with yet."* The `text-embedding-3-large` figures above come from
separately recorded runs written into the project overview (copied at the end) and the old `config.py` comments,
not from a single head-to-head table. The six local and Voyage models were never scored at all —
no key, or too slow on this CPU. So the honest statement is: **OpenAI and Isaacus were both
measured and are close; the other six were registered but never benchmarked.**

## 2. Query builder

A real head-to-head, `benchmarks/query_builder_benchmark.md`, six ways over the same 48 findings (on
`kanon-2-embedder` with document text `title`, so only the query text differs):

| way | dev found@5 (+refs) | test found@5 (+refs) |
|---|---:|---:|
| the finding as written | 61/103 (73/103) | 24/38 (27/38) |
| finding + LLM rewrite | **76/103 (94/103)** | 28/38 (33/38) |
| `openai/gpt-5.4-mini` writes the queries | 70/103 (86/103) | **32/38 (35/38)** |
| `openai/gpt-5-nano` | 66/103 (83/103) | 28/38 (30/38) |
| `deepseek/deepseek-v4-flash` | 74/103 (87/103) | 26/38 (30/38) |
| `mistralai/mistral-nemo` | 59/103 (75/103) | 21/38 (28/38) |

A model writing the queries beats the raw finding by a wide margin, and the weakest model
(`mistral-nemo`) is worse than no rewrite at all. That is why `USE_LLM_QUERY_REWRITE` is on and why
the templates remain as the per-point fallback: a bad query is worse than a plain one.

The deployed builder is `gpt-5.6-luna`, chosen later for the same reason Agent 1 uses it (C1:
cost, and temperature 0 with reasoning off). It was not in this table.

## 3. Document text

What each chunk is embedded as, swept against every query mode on the dev split:
`header+paragraph` scored **91/103 dev and 36/38 test** with cross-references, against **89/103 and
36/38** for the `title` text the model originally ran with. Small, and it won, so it stayed.

## 4. Cross-reference expansion

Following each result's partners in `agent3/rag/cross_refs.py` (one hop) is worth more than any model
choice: **dev found@5 rises from 61/103 to 73/103, test from 24/38 to 27/38**, and with the LLM
rewrite from 76/103 to 94/103. It costs precision, because more articles come back. The map is 28
articles and 34 pairs, hand-approved; it is kept.

## 5. Reranking — wired, off, and never actually benchmarked

**This is the one known way to lift Agent 3's precision, and the reason `agent3/rag/rerank.py` survives
the cleanup.** Three rerankers are wired and registered in `config.RERANKERS`:

| name | provider | how it runs | cost |
|---|---|---|---|
| `kanon-2-reranker` | Isaacus API | scores 0–1, chunks long articles itself | $0.35 per million tokens |
| `ms-marco-minilm` | local cross-encoder | ~40 ms per article on this CPU | free, needs torch |
| `qwen3-reranker-0.6b` | local Qwen3 | ~2 s per article, so ~40 s per point | free, needs torch |

**How it is wired.** `retrieve.paragraphs_for` fuses the vector and keyword rankings, then, if
`AGENT3_RERANKER` names one, calls `rerank.score_passages(text, candidates, reranker)` and reorders
by that score before `MIN_RELEVANCE` and the top-N cut. Turning one on is a change to
`AGENT3_RERANKER` plus a key (or, for a local one, the packages commented out at the end of the repo root's
`requirements.txt`) —
nothing else. Scores are cached per (reranker, query, article) in `agent3/embeddings/rerank_scores.json`.

**What it reads the candidates against** is `AGENT3_RERANK_AGAINST`, and that was measured on the
fixtures, best candidate against a random paragraph: `evidence` alone separates them **2.2×**
(worst case 1.4×), `queries` alone **32×** (worst 4.2×), both together **9×** (worst 4.3×). Both is
the default: a legal reranker scores raw code evidence about as highly as an unrelated paragraph,
so the queries carry the documents' vocabulary while the evidence keeps what is specific to the
point.

**What it scored on the eval set: nothing.** `benchmarks/embedding_benchmark.md` promises a reranking
section and does not have one — the run never happened before the Isaacus key went away. What
exists is the scale: over the fixtures Kanon scored unrelated paragraphs at a median of **0.0020**
(90th percentile 0.0043) while the paragraphs it kept ran from **0.0049** upwards, which is what the
old `MIN_RELEVANCE = 0.004` was calibrated against. The bands overlap, so even that was a floor
against nonsense rather than a quality bar.

So "a reranker would lift precision" is a **reasoned expectation, not a measured result in this
project**. What is measured is the cost of not having one: without a reranker `relevance_score` is
the fusion score, which measures whether two rankings agree rather than whether an article applies.
Over the three fixtures, 220 candidates, every point's top three scores between **0.029 and 0.045
whether its articles are right or wrong** — so no threshold on that scale can separate them, and
`MIN_RELEVANCE` is now set (0.0165) only to drop what nothing agreed on.

## 6. Kept per point: 3 or 5

Measured 2026-09-21 on broken_shop and on Flask-O-shop, a repo nothing was tuned against, marking
every delivered article right, defensible or wrong:

| | points with ≥1 right article | right | defensible | wrong | of |
|---|---:|---:|---:|---:|---:|
| Flask-O-shop, top 3 | 11 of 14 | 19 | 5 | 18 | 42 |
| Flask-O-shop, top 5 | **14 of 14** | 32 | 9 | 28 | 69 |
| broken_shop, top 3 | 11 of 12 | 21 | 6 | 9 | 36 |
| broken_shop, top 5 | **12 of 12** | 34 | 8 | 18 | 60 |

**Five was chosen.** The right-answer rate barely moves (45%→46%, 58%→57%), but four points that
had no correct article at three gained their only one at rank 4 or 5: `GET /search` gained LAW
13(2), `POST /stripe-webhook` gained LAW 11(3), `POST /admin/edit` gained IR 23, and broken_shop's
`phone` field gained LAW 13(1). A missing article cannot be recovered downstream; a wrong one is
filtered by Agent 4's relevance gate. Token budgets are not a constraint on this project.

## 7. Provider

Agent 3 calls **OpenAI only**, on `OPENAI_API_KEY`. OpenRouter was used while the OpenAI project
was over its spend limit and is no longer registered; `evaluation/openrouter_evaluation.md` keeps
that recipe for Agent 1, including why OpenRouter cannot pass temperature 0 to this model. A live
audit on 2026-09-21 confirmed it: 24 requests on a full run, all to `api.openai.com`, the embedding
replies reporting `text-embedding-3-large` and the chat replies `gpt-5.6-luna`.

## Appendix: the project overview's measurements, copied

The teammate's `agent3/docs/project_overview.md` recorded the embedding measurements section 1 cites. The overview was
removed as out of date on 2026-09-25, so its section 4, "How well it works", is copied here word for word, and
the figures no longer depend on a tag. The overview as a whole is still at the tag: `git show
before-cleanup:agent3/docs/project_overview.md`.

> Measured on 48 findings written the way an agent would send them, split 34 for tuning and 14 kept
> for the final check. Each has the articles that apply, 141 in total.
>
> | | Search alone | Full pipeline |
> |---|---:|---:|
> | Relevant articles found (tuning set) | 78/103 | **91/103** |
> | Relevant articles found (held-out set) | 29/38 | **36/38** |
> | A relevant article in the top 5 | 94% | **97% dev, 100% test** |
> | Position of the first relevant article (MRR) | 0.80 | **0.76 dev, 0.84 test** |
> | Paragraphs sent per point | 5 | 5 |
> | Cross-reference citations beside them | — | about 4.5, looked up rather than sent |
>
> Measured live end to end on `text-embedding-3-large`: 48 findings in 34 seconds, 0.7 s each. The
> same pipeline on `kanon-2-embedder` (Isaacus), which ran the project for a while, reaches 96/103
> on the tuning set and 35/38 on the held-out set, so the two remain close; the choice of OpenAI is
> the user's.
>
> The confidence is honest: articles given 0.8 were relevant about 80% of the time, those under 0.1
> about 4%.
>
> **What these numbers don't prove.** The findings were written by Claude and the expected articles
> were also checked by Claude (recorded as `"verified_by": "claude"` in `agent3/tests/eval_set.json`), so the
> check is not independent; spot-checking it is the cheapest way to make the numbers trustworthy. The
> held-out set has only 14 findings, so one finding moves a score by about 0.07. And real findings
> from the scanning agent will be messier than these.
