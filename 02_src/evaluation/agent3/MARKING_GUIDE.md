# Marking guide

Every marker follows this — model or person. Two markers' numbers only mean something if they
applied the same rules, and the 20-article sample exists to check that they did.

## The one question

> **Does this article state a duty, a right or a prohibition that this point's own facts engage,
> such that Agent 4 could cite it to decide this point?**

Not "is this article real law" — they all are. Not "is it about privacy" — the whole corpus is.
Agent 4's job is to call each point violated, unclear or satisfied and rate its severity. An article
earns `right` when it is what Agent 4 would weigh the point against.

## The three marks

| mark | rule |
|---|---|
| **right** | The article states the duty this point is about. |
| **defensible** | Real law, the right area, a competent reviewer could cite it — but it is not the duty this point is about. A neighbouring duty, or the right article pointing at the wrong sub-duty. |
| **wrong** | The article's own conditions are not met by this point's facts. |

### Worked examples, from real output

**right** — `national_id at models/user.py:12` → **LAW 13(1)**

> *lead-in:* "When collecting Personal Data directly from the Data Subject, the Controller shall
> take appropriate measures to inform the Data Subject of the following upon Collection:"
> *(1)* "The legal basis for collecting their Personal Data."

The point is an ID column filled from a signup form. Collecting directly from the data subject is
exactly the trigger, and the duty to state the legal basis is what Agent 4 checks. Cite it.

**defensible** — `email at models/user.py:10` → **IR 8(1)**, right to request destruction

> "The Controller shall destroy Personal Data in any of the following cases: a) Upon Data Subject's
> request. …"

Real, and genuinely engaged by holding an email address. But this point is about collecting it
without consent, not about destroying it. A reviewer could cite it; it is not the duty at issue.

**wrong** — `phone at models/user.py:11` → **LAW 27(3)**, processing for scientific, research or
statistical purposes

> "Personal data may be collected or processed for scientific, research, or statistical purposes
> without the consent of the Data Subject in the following situations: … (3) if … required by
> another law …"

An online shop does no research. The article's own condition — a research purpose — is not met.
The words "without the consent of the Data Subject" made it look like a lawful-basis article to an
embedding. That is the whole failure mode this mark exists to count.

## The four settled cases

### 1. A penalty article (LAW 35, LAW 36, LAW 38) → **wrong**

A penalty is the consequence of breaching a duty, never the duty a point is checked against.
LAW 36(1)'s fine of up to five million Riyals does not help anyone decide whether the email field
was collected lawfully; it says what follows if it was not. Consequences are Agent 5's, in the
action plan, not Agent 4's per-point verdict.

**They are counted a second time, on their own line.** These articles stay *retrievable* on purpose
— a founder needs to read them — so "true but unhelpful here" is worth telling apart from
misleading matches like IR 30. Every report gives a `penalty` count beside the `wrong` count.

*The one exception:* `right` if the point is itself about enforcement exposure. No point in the
three repos is.

### 2. A real duty, but not this finding's → **wrong**

Unless it clears the `defensible` bar above. "States a genuine obligation" is never enough on its
own, because every article in the corpus does.

### 3. A lead-in paragraph versus a numbered paragraph

**The article is the unit of judgement.** Label articles, not paragraphs. Then, if the article
applies:

| what arrived | mark |
|---|---|
| the lead-in alone (no paragraph number) | **right** — the lead-in is where the duty is stated |
| the numbered paragraph that is the point's duty | **right** |
| a *different* numbered paragraph of that same applying article | **defensible** — right article, wrong sub-duty |

A label may name a paragraph when one is specifically on point (`{"doc": "LAW", "article": 13,
"paragraph": 1}`); leave `paragraph` out to mean the article as a whole. The harness works the
`defensible` case out from that, so no marker has to enumerate paragraphs.

Twenty per cent of the corpus is a numbered paragraph that states no duty on its own — LAW 13(1) is
"The legal basis for collecting their Personal Data." and nothing more. That is why the output
carries `lead_in`, and **you read the lead-in before marking.**

### 4. A curated match → **not scored**

A curated match was looked up from a hand-verified map, not retrieved. Scoring it for precision or
hit rate would measure that map against itself, and it would flatter every number. Curated points
are excluded from hit rate, precision and rank entirely, and checked exactly instead by
`tests/test_checklists.py`: the right articles, `relevance_score: null`, `found_by: ["curated"]`.

In the 20-article hand sample a curated row still appears, with `source: curated` visible, and is
marked only for *whether the mapping is correct* — not for whether retrieval found it.

## How to mark

1. Read the point's **evidence** and the **founder's answers** first.
2. Read the article, **including its `lead_in`**.
3. Mark, and write one line of reason. A mark with no reason is not a mark.
4. **Only then**, if you must, look at the rank or the score.

Never mark in rank order down a list — it invites "the first few must be right". The sample CSV is
shuffled by a seeded generator for this reason.

## Writing labels

A label is only independent if it was written **without seeing what the system returned**.

The evaluation set this replaces failed that test: of its 141 expected articles, **33 were added
during a review that displayed the pipeline's own output, ranks and confidence scores, and 27 of
those were added because the system had returned them.** Nothing was ever removed. A process that
can only add articles the system found can only raise recall.

So:

- Draft labels from `data/chunks.jsonl`, the point's evidence and the founder's answers. Nothing
  else. `eval/worksheets/<repo>.points.md` is that, and nothing else, by construction.
- **Commit the signed-off labels before the first scoring run.** The harness records the labels
  file's SHA-256 with every result, so a label edited after a run shows up as a changed hash beside
  changed numbers.
- A label may be corrected afterwards — additions **and removals** — but only by a committed diff
  with a written reason, reporting the score before and after.
- Anything a scoring run suggests is a missing label goes on a candidates list, not into the
  labels.
