# The fresh labelling session

Paste everything below the line into a **brand-new Claude Code session**, opened in the folder
`scripts/label_kit.py` builds. Not this repo. A session that has read Agent 3's output cannot
un-read it, and hiding the screen does not remove what it remembers — which is exactly the failure
found in the old evaluation set, where 33 of 141 expected articles were added after a reviewer saw
what the pipeline returned.

**Build the folder first, outside this repository and outside `SDA`:**

```bash
python -m scripts.label_kit clean_shop flask_o_shop "C:/Users/user/Documents/pdpl-label-kit"
```

Location is part of the isolation, not a detail. Claude Code loads `CLAUDE.md` from the working
directory **and every parent**, along with that project's memory and its `.claude/skills/`. Opened
anywhere inside this repo, the fresh session would be handed Agent 3's frozen contract, its three
retrieval scopes and the curated legal-basis mapping before it read a word of the law — the exact
contamination this arrangement exists to prevent. `SDA` is out too: it holds four other copies of
this project, one `cd ..` away.

The kit contains seven files and refuses to copy anything that names an article Agent 3 delivered:
`chunks.jsonl`, `MARKING_GUIDE.md`, `PROMPT.md`, and each repo's `.points.md` and `.points.json`.
**`PROMPT.md` is only the half of this file below the rule** — this preamble is for you, names this
repo's paths, and is not copied.

**Two ordering rules that keep this worth doing:**

1. **Do not mark the 20-article sample until after these labels are signed off.** The sample shows
   real delivered articles for the test repos. Marking it first would put those articles in front
   of the person signing the labels, which is the contamination this whole arrangement exists to
   avoid.
2. **Commit the signed-off labels before the first scoring run.** The harness records the labels
   file's SHA-256 with every result, so a label edited afterwards shows as a changed hash next to
   changed numbers.

---

You are labelling which articles of the Saudi PDPL apply to a set of software findings. This is
reference data for evaluating a retrieval system. **You are not being asked to run, see or reason
about any system's output, and none is available to you — that is deliberate.**

## Your files

- `chunks.jsonl` — the complete corpus: the PDPL (`LAW`), its Implementing Regulation (`IR`), and
  the Regulation on Personal Data Transfer outside the Kingdom (`TRANSFER`). One JSON object per
  line with `doc`, `article`, `paragraph`, `title`, `text`, `kind`. This is the only source of law
  you use.
- `MARKING_GUIDE.md` — the rules. Read it fully before you write a single label. Every other
  marker on this project uses the same file, and the labels are only comparable if you apply it as
  written.
- `<repo>.points.md` — the points to label, each with its evidence (the file, the line, the code)
  and the founder's own answers to the clarifying questions.
- `<repo>.points.json` — the same, with empty `right` and `defensible` arrays for you to fill in.

## What to do

For each point in each `.points.json`:

1. Read the point's **evidence** and the **founder's answers**.
2. Work out which articles a competent reviewer must read to decide that point.
3. Fill in `right` and `defensible`, each entry as
   `{"doc": "LAW", "article": 13, "why": "one line"}`. Add `"paragraph": 1` only when one specific
   numbered paragraph is the duty; leave it out to mean the article as a whole.
4. Write the `why` for every entry. **An entry with no reason will be rejected by the harness.**
5. Leave `notes` for anything the next reader needs — an ambiguity, a judgement you were unsure of.

Aim for roughly **3 to 6 `right` articles per point**. `right` means *the duty this point is
about*, not *every article that is arguably engaged*; the second kind goes in `defensible`.

## Rules you must not break

- **Use only `chunks.jsonl`.** Do not search the web, do not use remembered knowledge of the PDPL,
  do not cite an article you have not read in that file. If your memory and the file disagree, the
  file wins.
- **Never add an article because you think a search engine would return it.** You are writing what
  *should* come back, not predicting what will.
- **Do not try to find, infer or reconstruct any system output.** If you find yourself wondering
  what a retriever would rank first, stop — that thought is the contamination.
- **Do not open any other folder, or this project's git history.**
- Leave `split`, `state`, `verified_by` and `signed_off` empty. A person fills those in when they
  sign the labels off.

## The three marks, in brief — the guide is authoritative

- **right** — the article states the duty this point is about.
- **defensible** — real law, right area, a competent reviewer could cite it, but it is not the duty
  this point is about.
- **wrong** — you do not write these. Anything you do not list is wrong by default.

Four settled cases, all spelled out in the guide: **penalty articles (LAW 35, 36, 38) are never
`right`**; "states a genuine obligation" is never sufficient on its own; label **articles**, not
paragraphs, except where one paragraph is specifically the duty; and there is nothing to label for
a point whose articles were looked up rather than searched.

## When you are done

Write each `.points.json` back in place, and print a short summary: how many points, how many
`right` and `defensible` in total, and any point you were genuinely unsure about, with the reason.
Say plainly if a point's evidence was too thin to label confidently — a flagged uncertainty is
worth more than a confident guess.
