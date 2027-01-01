# Agent 3, evaluated

One page. Scored 2026-09-22 against the signed labels at tag `labels-signed`. Full tables in
`evaluation/agent3/reports/20260922T083038Z.md`; the sample in `evaluation/agent3/sample/agreement.md`.

## The headline numbers

Strict counts only the articles the labels call **right**. Lenient also counts **defensible** —
a real duty in the right area, but not the one the finding turns on.

| | points | articles delivered | hit rate | precision | rank of first right |
|---|---:|---:|---:|---:|---:|
| clean_shop | 7 | 35 | **43%** | **17%** | 1 |
| Flask-O-shop | 14 | 68 | **64%** | **31%** | 2 |
| **both test repos** | **21** | **103** | **57%** | **26%** | 1.5 |
| the same, lenient | 21 | 103 | 100% | 55% | 1 |

27 right, 30 defensible, 46 wrong. **Penalty articles delivered: 0** — no founder was handed
LAW 35, 36 or 38 in place of the duty they had actually missed.

**Every point received at least one article in the right area** (lenient hit rate 100%), and the
first such article is usually rank 1. **9 of 21 points received no *right* article.** That is the
number to plan against: Agent 3 is deliberately liberal, because a missing article cannot be
recovered downstream and a wrong one can be dropped, so **Agent 4's relevance gate is not
optional.**

**Both fixed checklists pass, 30 tests.** The Competent Authority's own powers never appear; a
public-entity article appears only if the founder is one; clean_shop never reaches the Transfer
Regulation; the glossary is never an answer; every match resolves to a point and every pointer
lands; each repo carries exactly one curated legal-basis point, carrying the mapped articles with
no relevance score and citing the answer it rests on.

## What the evaluation did

1. **The old evaluation set was discarded.** Of its 141 expected articles, 33 were added during a
   review that displayed the pipeline's own output, ranks and scores — 27 because the system had
   returned them — and none was ever removed. Its "97% / 100%" does not reproduce and is not quoted.
2. **Labels for the two test repos were drafted in a separate, uncontaminated session,** in a folder
   outside the repository, given only the corpus, the marking guide and each point's evidence and
   founder answers. No system output, no project files.
3. **A written marking guide came before any marking,** settling the four hard cases in advance: a
   penalty article, a real duty that is not this finding's, a lead-in against a numbered paragraph,
   and a curated match.
4. **Every drafted label was reviewed by hand, point by point,** with a reason recorded for each
   change and the draft kept beside it. Both versions are committed: `labels-draft` and
   `labels-signed`.
5. **The labels were committed and signed before the first scoring run.** Every result records the
   labels file's SHA-256, and the harness refuses an unsigned labels file outright.
6. **Scoring never calls the model.** Queries come from the cache; a miss fails loudly.

## Honest limits

- **One human reviewer.** No second marker, so there is **no independent human agreement figure.**
- **The blind hand-marking of the 20-article sample was not done** — there was no time. In its place
  is a **Claude-against-labels consistency check**: 83% raw agreement, Cohen's kappa 0.75 on 18
  comparable rows. That is not validation. The same session had already reviewed all 21 labels, so
  it measures internal consistency, not independence. **All three disagreements run one step in the
  same direction — Claude marks more generously** — which is exactly the bias a marker who has seen
  the output would have.
- **10 of the 13 marks the review changed moved upward**, which is the direction that flatters the
  system. Two things bound that risk. None of the 13 changed marks was on an article Agent 3
  actually delivered for that point, and **re-scoring the same output against the unreviewed draft
  labels gives identical numbers** — 57% strict hit rate, 26% strict precision, the same
  right/defensible/wrong counts. The review did not move the score.
- **Two disagreements about the law are recorded, not resolved,** both on LAW 29 on clean_shop.
  Changing Agent 3 to match would be tuning to the test set. Neither costs anything measurable:
  LAW 29 is absent from clean_shop's output **with the cross-border scope switched off as well**, so
  the scope is not what keeps it out. The second is still a real design gap — Agent 4 can never
  reach a "satisfied" verdict on cross-border transfer from what Agent 3 sends, and `EXPECTED.md`
  now tells its author to issue that verdict directly.
- **`relevance_score` does not measure relevance.** Without a reranker it is the rank-fusion score,
  which measures agreement between two rankings. Every point's top three fall between 0.029 and
  0.045 whether the articles are right or wrong.
- **Two repos, 21 points, 103 articles.** Small. clean_shop is a deliberately compliant app, so its
  lower strict rate is partly that there is less to find.

## One result worth acting on

The **rules-only query builder scores better on both strict metrics** — 57% against 43% on
clean_shop, 71% against 64% on Flask-O-shop, with higher strict precision on both — while the model
builder wins on lenient hit rate (100% against 57% and 93%). The model's queries reach more of the
right area; the templates hit the exact duty more often. Worth a decision rather than a default.
