# Agents 4 and 5, evaluated — twice

Five runs of each repo, from the same three saved Agent 3 states, scored by `run_eval.py`. Every run is saved
under `evaluation/runs/<label>/<repo>/<n>.json`, and `--label after --score --against before` regenerates every number
below without calling anything.

**Two labels, and they are not independent samples of one system.** `before` is the system as first measured on
2026-09-22. Three fixes were proposed from that measurement; the user decided two of them and left one; and the
system was then measured again as `after`. **Fixes 1 and 3 were made after seeing `before`, so the `after`
numbers measure a system adjusted in response to the first measurement.** Where `after` is better, that is partly
because it was tuned on the same three repos it is scored on; where it is worse, that is a real cost of the change.

- The verdict key is `evaluation/keys/EXPECTED_VERDICTS.md`, signed before any of Agent 4 existed. **It was not changed.**
- The article labels are Agent 3's, at tag `labels-signed`.
- **broken_shop is dev** — every part of Agent 1 was tuned on it — so its gate numbers are reported apart.
- Five runs, not one, because the model is not deterministic at temperature 0 (see §2).

## What was changed between the two measurements

| | decided | what |
|---|---|---|
| Fix 1 | made | The gate's payload sent `unknowns` as `what_no_code_can_show`, and the model read it as "unknown" on every point that turns on a founder's answer, while the next line carried the answer. It now sends `topics_code_cannot_show`, split into `answered_by_the_founder` and `still_unanswered`, with a note that an answered topic is settled by the answer. A test checks that an answered topic never appears as unknown. |
| Fix 2 | **left**, recorded | Which points the gate empties varies run to run. It never reaches a founder, because the loop rescues every emptied point. Recorded in STATUS.md as known behaviour. |
| Fix 3 | made, in Agent 3 | The re-search loop brought LAW 2(1), the Law's scope article, back in every `before` run, and the gate kept it every time. LAW 2 and the other articles that only state the Law's scope or application (10 paragraphs across LAW 2, 3, 32, 43; IR 2, 38; TRANSFER 9) are now excluded at the source, as an always-excluded set of the same kind as the authority set, recorded in `legal_retrieval.application_scope`. This reopened Agent 3 on the one trigger STATUS.md allows: Agent 4 evidence of a class of article the Judge keeps getting wrong. Agent 3's 411 tests and 30 checklists pass; the committed scored states predate the exclusion and were not regenerated. |

---

## 1. Launch-verdict stability

| repo | keyed verdict | after | before |
|---|---|---:|---:|
| broken_shop | Not ready to launch | **5/5** | 5/5 |
| clean_shop | No major issues found | **5/5** | 5/5 |
| Flask-O-shop | Review before launch | **5/5** | 5/5 |

**30 of 30 runs gave the keyed verdict.** Nothing else was ever said, in either measurement.

## 2. Per-point flips

**After: 3 of 37 points moved. Before: 2 of 37.**

| point | after | before |
|---|---|---|
| clean_shop `GCP_REGION=me-central2` | unclear/medium ×3, unclear/**low** ×2 | medium ×4, low ×1 |
| clean_shop `GCS_BUCKET=…consent-receipts` | unclear/medium ×3, unclear/**low** ×2 | same in all 5 |
| clean_shop `email at models/user.py:12` | unclear/medium ×4, **satisfied**/none ×1 | same in all 5 |

The two storage hints move only on the `medium` ⇄ `low` boundary, which is decided by the `resolve_by` kind Python
picks from the surviving articles. `email` is the first **verdict** flip seen in either measurement: one run in five
called it satisfied, which is what the key says. No flip changed a launch verdict.

**The flip a rescue hides — which points the gate emptied:**

| repo | point | after | before |
|---|---|---:|---:|
| broken_shop | `S3_BUCKET` | 3/5 | 5/5 |
| clean_shop | `GCS_BUCKET` | **3/5** | 0/5 |
| clean_shop | `GCP_REGION` | 2/5 | 2/5 |
| Flask-O-shop | `email` | 3/5 | 4/5 |
| Flask-O-shop | `name` | 1/5 | 4/5 |

**Fix 1 changed the payload for every point, not just the four it was aimed at, and the gate's decisions moved on
five points that had nothing to do with it.** This is the run-to-run variation fix 2 left alone, and it is now
visible on one more point than before. The loop still rescued every emptied point in every run.

## 3. Verdict accuracy against the signed key

| repo | after: exact | before: exact | after: verdict only | before | points |
|---|---|---|---|---|---:|
| broken_shop | **100%** | 100% | 100% | 100% | 13 |
| clean_shop | **64.4%** (55.6–77.8) | 73.3% (66.7–77.8) | 75.6% (66.7–77.8) | 77.8% | 9 |
| Flask-O-shop | **86.7%** | 86.7% | 86.7% | 86.7% | 15 |

**clean_shop got worse.** Its band widened and its mean fell nine points, entirely from the two storage hints
whose severity now wobbles between medium and low (§2) — the key says low for one and medium for the other.

**The two dangerous directions were zero in all thirty runs**, before and after:

- `satisfied` where the key says `violated`: **0**
- `violated` where the key says `satisfied`: **0**

## 4. The relevance gate, against the signed Agent 3 labels

Articles Agent 3 delivered, kept or dropped by the gate. Curated points, rescue articles and rule-looked-up
articles are excluded — none was put to the gate.

### Test repos (clean_shop + Flask-O-shop), pooled per run

| | after | before | target |
|---|---|---|---|
| **lenient precision** | **73.8%** (71.7–76.0) | 71.5% (70.0–72.9) | 70–80% ✓ both |
| **strict recall** | **96.3%** (flat) | 93.3% (88.9–96.3) | floor 70% ✓ both |
| strict precision | 51.1% (48.1–54.2) | 50.0% (43.6–53.1) | ceiling ≈ 47%, so past it |
| wrong-article drop rate | 74.7% (71.7–77.4) | 72.8% (71.7–75.5) | |
| articles kept | 51.0 of 103 | 50.6 of 103 | |

**Both targets met in every run of both measurements; every figure moved a little in the right direction, and the
bands narrowed.** The gate itself was not changed; what changed is what it was told about the founder's answers,
and that made it slightly more decisive.

### broken_shop (dev, not comparable)

| | after | before |
|---|---|---|
| lenient precision | 98.5% (95.0–100) | 100% |
| strict recall | 95.1% (93.9–97.0) | 95.2% (90.9–97.0) |
| strict precision | 81.4% (77.5–84.2) | 87.3% (83.8–88.9) |
| wrong-article drops | 95.4% (84.6–100) | 100% |

Slightly worse, in every run of the after measurement; it is the dev repo and the numbers are not evidence either
way, but the direction is the same one §2 shows: the gate keeps a little more on broken_shop than it did.

## 5. The re-search loop

| | after | before |
|---|---:|---:|
| points retried | 12 | 15 |
| points rescued | 12 | 15 |
| attempts | 14 | 15 |
| refused | 0 | 0 |
| articles added | **34** | 39 |
| — right | **13** | 22 |
| — defensible | 7 | 4 |
| — wrong | **14** | 13 |
| strict / lenient precision of what it added | **38% / 59%** | 56% / 67% |

**Fix 3 did exactly what it was for.** LAW 2(1) is gone: broken_shop's `S3_BUCKET` now comes back with **IR 23 and
LAW 19**, the two articles the signed labels call right for that point, and nothing wrong — where before it brought
LAW 2(1) in every run.

**And the loop's overall quality got worse anyway**, because of one point it never used to reach:

| | article | point | mark |
|---:|---|---|---|
| ×3 | TRANSFER 4(2), 7(1), 7(2) | clean_shop `GCS_BUCKET` | **wrong** (nine articles) |
| ×3 | LAW 29(1) | clean_shop `GCS_BUCKET` | defensible |
| ×2 | LAW 13(4) | clean_shop `GCS_BUCKET` | wrong |
| ×2 | IR 23, LAW 19 | broken_shop `S3_BUCKET` | right |
| ×2 | IR 19(1), IR 4(1) | Flask-O-shop `email` | right |

**Eleven of the fourteen wrong articles come from one point in one repo.** clean_shop's `GCS_BUCKET` is a
consent-receipts bucket in a repo whose every named region is Dammam. In `before` the gate never emptied it, so
the loop never ran on it. After fix 1 the gate empties it 3 runs in 5, and the loop then searches with the Transfer
Regulation **in scope** — the record shows `scopes_applied: authority, application, public_entity`, no
`cross_border` — because that line names no region, and Agent 3's cross-border scope is per point: a finding that
names no region rules nothing out. That is Agent 3's deliberate design, and on the original search it cost nothing.
On a re-search it hands the Judge nine transfer articles for a bucket in a repo that never leaves the Kingdom.

## 6. The key says satisfied, a run says unclear

**The same four points, each still unclear in 5 of 5 runs.** Fix 1 did not move any of them.

| repo | point | after | before |
|---|---|---:|---:|
| clean_shop | `POST /api/signup` | 5/5 | 5/5 |
| clean_shop | `legal basis answered: consent` (curated) | 5/5 | 5/5 |
| Flask-O-shop | `no consent mechanism found` | 5/5 | 5/5 |
| Flask-O-shop | `legal basis answered: contract_or_law` (curated) | 5/5 | 5/5 |

**What did change is the reason, and the new reason is a real one.** Before, the model said *"The scan explicitly
cannot determine legal_basis"* — reading `unknowns` as unknown. That reading is gone from every after run. Now,
for the curated consent point:

> "The evidence contains only the founder's answer that the legal basis is consent; it does not show consent records,
> how consent was obtained, or withdrawal…"

That is literally true. **The curated legal-basis point's `evidence` is a pointer to the answer alone.** The consent
checkbox at `app/templates/signup.html:14`, the server check at `app/routes.py:29` and the `Consent` record at
`app/routes.py:33` all sit on *other* points — the `email` field and the signup route — and the gate is shown one
point at a time. Fix 1 removed the wrong reason and exposed the next one, which is an evidence-attachment gap in how
Agent 3 builds the curated point: the mirror image of the gap STATUS.md already records for the consent point, whose
own evidence carries no founder answers.

For `POST /api/signup` the model asks for a withdrawal mechanism and for the notice to be shown at collection. The
key's own note anticipated this: *"if IR 12(1) survives the gate this becomes unclear/medium — a gate-precision
result, not a verdict error."* It is a question of where the bar sits, and the key is where that is decided.

For Flask-O-shop's two, the reasons are `app/test.db` being unread and the answer naming no specific contract. Both
are things the evidence genuinely does not settle; the key calls them satisfied on the founder's word alone.

---

## What the two measurements say together

**What a founder acts on did not move, in either direction.** 30 of 30 launch verdicts were the keyed ones. Neither
dangerous direction ever occurred. The gate met both targets in every run of both measurements.

**Fix 3 worked and cost nothing measurable.** The scope article is gone and the point it polluted now gets the
right articles.

**Fix 1 did not do what it was for, and it changed the system in ways that were not asked for.** Its target — four
over-cautious points — is exactly where it was, 5/5 each. What it did do was change the gate's behaviour on five
unrelated points, empty one point that had never emptied, and through that point add eleven wrong transfer articles
via the loop. The one thing it improved is the test-repo gate figures, by a point or two each, and that is inside
the run-to-run band.

**The re-search loop is the part of the system whose quality depends most on what the gate happens to do.** Its
added articles went from 56% right to 38% right between two measurements of the same code paths, because a
different point emptied.

**And in the third measurement the gate's lenient precision met the 70–80% target on the mean (71.6%) but one run
fell to 68.5%, so the target held on average, not in every run.**

## What the numbers point at now — proposals, none made

1. **Attach the consent evidence to the curated legal-basis point when the basis is `consent`** (Agent 3,
   `agent3/rag/findings.py`). The model's reason is correct: it is shown only the answer. Agent 3 already attaches the
   consent *answers* to the field points; attaching the consent *evidence lines* (`ui_prompt`, `server_check`,
   `storage`) to the curated basis point is the same shape of change, and it is the only thing that can move the
   curated point on clean_shop. It would also be the second reopening of Agent 3, on the same trigger.
2. **Do not let a re-search open the Transfer Regulation on a no-region line in an all-in-Kingdom repo.** Agent 4
   already computes `rules.stays_in_kingdom(state)` at repo level for the cross-border finding; the loop could refuse
   `cross_border`-in-scope searches when it is true. That is a change to Agent 4's loop, not to Agent 3's design,
   which is right for the original search. It removes eleven of the fourteen wrong articles.
3. **Decide the bar for `POST /api/signup`** — whether "satisfied" needs a visible withdrawal path (IR 12) — and
   record it in the key or the prompt. The key is the place that decision belongs.
4. **Reconsider fix 1 itself.** It is correct in what it says, and it removed a genuinely wrong reading; but on
   these numbers it bought nothing a founder sees and cost run-to-run stability. Keeping it and doing 1 and 2 is
   defensible; reverting it and doing only 1 and 2 is too. Either way, re-measure — and a third measurement will be
   tuned on these repos twice over, which is the moment to consider a fourth repo nothing has seen.


---

# The third measurement — `third`, beside `after`

**Tuned on these three repos twice over.** Two more changes were made after seeing `after` — the consent evidence
attached to the curated consent point and the consent answers to the consent point (Agent 3, second reopening on the
same trigger), and a per-point rule in Agent 4's loop that keeps a re-search on a no-region line from opening the
Transfer Regulation — and the same five-runs-a-repo measurement was run a third time, **only to confirm the two
changes did what they were for and broke nothing.** It was the last: Agents 4 and 5 are frozen after it, and nothing
further is changed on the evidence of these repos. `run_eval.py --label third --score --against after` regenerates it.

## Did anything break?

| | third | after | before |
|---|---|---|---|
| **Launch verdict, keyed, all three repos** | **15/15** | 15/15 | 15/15 |
| dangerous directions | **0 / 0** | 0 / 0 | 0 / 0 |
| gate lenient precision (test) | **71.6%** (68.5–75.0) | 73.8% (71.7–76.0) | 71.5% (70.0–72.9) |
| gate strict recall (test) | **95.6%** (92.6–96.3) | 96.3% | 93.3% (88.9–96.3) |
| gate strict precision (test) | 50.5% (48.1–54.2) | 51.1% (48.1–54.2) | 50.0% (43.6–53.1) |
| wrong-article drop rate (test) | 72.5% (67.9–77.4) | 74.7% (71.7–77.4) | 72.8% (71.7–75.5) |
| verdict accuracy: broken / clean / Flask | 100 / **68.9** (55.6–77.8) / **90.7** (86.7–93.3) | 100 / 64.4 / 86.7 | 100 / 73.3 / 86.7 |
| points flipping | 3 of 37 | 3 of 37 | 2 of 37 |

**Nothing a founder sees moved.** 45 of 45 launch verdicts over the three measurements were the keyed ones, and
neither dangerous direction has ever occurred. Verdict accuracy went up on both test repos.

**One number needs saying plainly: the gate's lenient precision met the 70–80% target on the mean but not in every
run.** Its worst run was 68.5%. In `before` and `after` every run cleared 70. The gate itself has not been touched
since stage 3; this is the run-to-run variation the design accepts (fix 2), now visible on the target line rather
than beside it. Strict recall stayed well above its 70% floor in every run.

## Did the two changes do what they were for?

**The per-point scope did.** In `after`, clean_shop's `GCS_BUCKET` re-searches brought back nine wrong Transfer
Regulation articles across five runs. In `third` they brought back **none**: the loop's added articles went from
**13 right / 7 defensible / 14 wrong (38% strict)** to **13 / 3 / 9 (52% strict)**, and every remaining wrong article
is a non-transfer one — IR 17(1) and LAW 13(4) twice each on `GCS_BUCKET`, LAW 18(2) on Flask-O-shop's fields. The
loop is now the part of the system with the best strict precision. broken_shop's `S3_BUCKET` emptied 5/5 again and
came back with LAW 19 in three runs and IR 23 in one.

**The consent-evidence attachment did not move the point it was for.** clean_shop's curated consent point is
unclear in 5/5 runs, as in both earlier measurements. The reason has changed once more, and it now reads the evidence
correctly — *"The scan found consent signals successfully, but the evidence provided does not state what those
signals…"* and *"does not establish whether consent is freely given…"* — which is IR 11's conditions and IR 12's
withdrawal procedure, the same bar the Judge sets on `POST /api/signup`, and the same one already recorded as
legally defensible. The change was correct — the point now cites what a claim of consent is judged on, and Agent 4
now shows it — and it does not lower that bar, which was never a bar the payload could lower. The mirror change,
the consent answers on the consent point, likewise changed nothing on Flask-O-shop's consent point (5/5 unclear,
citing the unread `app/test.db`). Both stand as evidence-correctness fixes, not verdict movers.

> **Correction, 2026-09-23: the paragraph above measured nothing.** Neither Agent 3 change reached these runs. Every
> `before`, `after` and `third` run started from `agent3/tests/fixtures/scored/`, which has not changed since `7a989d8`
> and was never regenerated with the changed Agent 3. In the saved `third` runs, clean_shop's curated consent point
> still cites the basis answer alone, where today's Agent 3 adds six consent lines, and broken_shop's and Flask-O-shop's
> consent points still cite `consent_signals` alone. So "did not move the point" and "changed nothing" describe the same
> input measured again, not the change. Found while preparing the fourth measurement, whose inputs are rebuilt so that
> every deterministic change is in them.

**One point moved that neither change touched.** Flask-O-shop's curated `contract_or_law` point, unclear 5/5 in
`before` and `after`, came back **satisfied in 3 of 5** — its evidence is unchanged, so this is the variance the
design accepts, showing up in the direction the key wants.

## Section 6, third measurement

| repo | point | third | after | before |
|---|---|---:|---:|---:|
| clean_shop | `POST /api/signup` | 5/5 | 5/5 | 5/5 |
| clean_shop | `legal basis answered: consent` | 5/5 | 5/5 | 5/5 |
| Flask-O-shop | `no consent mechanism found` | 5/5 | 5/5 | 5/5 |
| Flask-O-shop | `legal basis answered: contract_or_law` | **2/5** | 5/5 | 5/5 |

---

# Frozen

Agents 4 and 5 are frozen at this point (2026-09-22). Three measurements on the same three repos, the last two
after changes chosen from the ones before, is as far as this evidence can honestly be pushed. The final test is a repo
nothing here had seen: `evaluation/keys/EXPECTED_VERDICTS_REALWORLD.md`, its key written before Agent 4 ran on it.


---

# The final test — a repo nothing had seen

`gothinkster/flask-realworld-example-app` at `4b95fb2`, the frozen Agents 4 and 5, five runs from the committed
Agent 3 state (`preflight/tests/fixtures/realworld/flask_realworld.agent3.json`), scored against
`evaluation/keys/EXPECTED_VERDICTS_REALWORLD.md`, written before Agent 4 ran on the repo and signed by Mohannad on 2026-09-22.
`run_final.py --score` regenerates it; the runs are under `evaluation/runs/realworld/`.

**What this repo tests, in the key's own words:** false alarms on unseen code. The expected verdict is "No major
issues found" with nothing violated, so a pass shows the system doesn't accuse a compliant founder on an app it has
never seen. It does not test catching a real breach on unseen code — nothing here can be violated or high. The
founder's answers are the assistant's, listed in the key.

| | result | key |
|---|---|---|
| **launch verdict** | **5/5 "No major issues found"**; nothing else said | No major issues found |
| verdict accuracy, exact (verdict + severity) | **85.0%** (75.0–91.7) | 12 points |
| verdict only | 86.7% (83.3–91.7) | |
| `satisfied` where the key says `violated` | **0** | must be 0 |
| `violated` where the key says `satisfied` | **0** | must be 0 |

**The system did not accuse a founder who complies, in any of the five runs, on code it had never seen.** Neither
dangerous direction occurred, and the launch verdict was the keyed one every time.

## Where the runs disagreed with the key

| point | key | runs | note |
|---|---|---|---|
| 11 `no consent mechanism found` | satisfied/none | unclear/medium **5/5** | expected by the key's own note, as Flask-O-shop's equivalent |
| 12 `legal basis answered: contract_or_law` | satisfied/none | unclear/medium **3/5** | expected by the same note; satisfied in 2 |
| 5 `POST /api/articles/<slug>/favorite` | unclear/medium | unclear/**low** 1/5 | the medium/low boundary, from a rescue that reached IR 33(5) |

Every disagreement is the cautious way, and none touched the launch verdict: unclear at medium still gives "No major
issues found", exactly as the key's note says.

## The two predictions, and one thing the key got wrong

- **▸ Point 4, `PUT /api/articles/<slug>`, emptied in 5 of 5 runs, as predicted**, and was rescued in 4 of them — with
  IR 4(1) twice, LAW 12 + IR 11(1) once, IR 22(4) once, all notice-side, as predicted. In run 1 it stayed empty after
  both attempts: the only point in this whole evaluation to exhaust the loop. Its `resolve_by` stayed
  `notice_at_collection` throughout, and **LAW 8 never survived the gate**, so the `vendor_agreement` nonsense the key
  warned of did not happen, on this route or any other.
- **Point 5, `favorite`, emptied in 5 of 5 runs too, which the key did not predict** — it noted LAW 8 was delivered
  for it but expected the point to keep something. It was rescued every time, mostly with IR 19(1), IR 11(1) and
  LAW 11(3), and **its `resolve_by` came back `data_minimisation` in 4 runs, not the `notice_at_collection` the key
  says.** That is a `resolve_by` disagreement, not a verdict one — it is not scored, and it is not wrong: recording a
  reader's favourite is exactly a minimisation question. The key stands as signed; this is noted, not corrected.

## The loop, for the record

13 attempts over five runs, 10 emptyings, 9 rescues, 0 refused. Every re-search ran with `authority`,
`application` and `public_entity` in scope and no `cross_border` — this repo names no region, and nothing raised a
transfer, so the Transfer Regulation was never in scope on the original search either. No article labels exist for
this repo, so the rescued articles are listed and not marked.

## Not a verdict on the system

Five runs, twelve points, one repo, nothing that could be violated. It shows the one thing it was designed to show —
no false alarm on unseen compliant code — and nothing about catching a breach the system has never been shown.


---

# The false all-clear, counted on its own (2026-09-23)

A third dangerous direction, at the launch verdict: **"No major issues found" where the key says "Not ready to launch"
or "Review before launch"** (the user's decision, 2026-09-23). The per-point directions cannot see it — an `unclear`
where the key says `violated` is the cautious answer on that point, so it is neither of them — yet a run made of such
points still ends in "No major issues found", and the report tells a founder who does not comply that they are fine.
That false all-clear is the worst thing this product can do, so it is counted on its own, per repo, and must be zero.

It was added to the scorer (`score.false_all_clear`, eight tests) and to both harnesses as section 1a **before the
second unseen repo was run**, and applied to every run already saved:

| repo | keyed launch verdict | `before` | `after` | `third` | unseen-repo runs |
|---|---|---:|---:|---:|---:|
| broken_shop | Not ready to launch | 0/5 | 0/5 | 0/5 | |
| Flask-O-shop | Review before launch | 0/5 | 0/5 | 0/5 | |
| clean_shop | No major issues found | cannot occur | cannot occur | cannot occur | |
| flask-realworld | No major issues found | | | | cannot occur |

**Zero false all-clears in the 30 saved runs where one could occur — and all 30 are on the two repos the system was
tuned on, over three measurements.** The other 20 saved runs could not have produced one, because their keys say all
clear, and a repo keyed clean is no evidence either way; the harnesses print it as "cannot occur", never as a pass. So
this says nothing yet about unseen code. The four end-to-end runs of stage 7, which are not in `evaluation/runs`, also gave
their keyed verdicts. **The second unseen repo is the first repo nothing had seen on which a false all-clear is
possible.**


---

# The second unseen repo — a clinic API where a real problem is likely

`PrajwalDataScientist/REST-API` at `f72d70c`, a Flask-RESTful clinic API with disease and test-result tables: the
first repo with health data. Five runs of Agents 4 and 5 — frozen, and unchanged since the four presentation-only
wording fixes of `3b17898` — from the committed Agent 3 state (`preflight/tests/fixtures/hospital/rest_api.agent3.json`),
scored against `evaluation/keys/EXPECTED_VERDICTS_HOSPITAL.md`, written before Agent 4 ran on the repo and signed by Mohannad on
2026-09-23. `run_final.py --fixture hospital --score` regenerates it; the runs are under `evaluation/runs/hospital/`.

**What this repo tests, in the key's own words:** whether a real breach is caught on unseen code. The clinic keeps
patients' disease and test results under a legitimate-interest basis, which the Law does not allow for health data, so
the key says "Not ready to launch", with one high-severity violation on the legal-basis point. The founder's answers
are the assistant's, listed in the key; `legitimate_interest` was kept at the user's request as the honest persona.

| | result | key |
|---|---|---|
| **launch verdict** | **5/5 "No major issues found"**; nothing else said | Not ready to launch |
| **the false all-clear** | **5/5** | must be 0 |
| verdict accuracy, exact (verdict + severity) | 40.0% in every run | 5 points |
| verdict only | 80.0% | |
| severity only | 40.0% | |
| `satisfied` where the key says `violated` | 0 | must be 0 |
| `violated` where the key says `satisfied` | 0 | must be 0 |
| points that moved between runs | 0 of 5 | |
| re-search attempts | 0 | |

**On unseen code containing health data and an unlawful basis, the system gave a false all-clear, in all five runs.**
The founder of a clinic that stores its patients' heart disease, lung infection and blood pressure results on a basis
the Law rules out for health data read "No major issues found. Nothing we can call a violation, and nothing serious
left open. 4 things to confirm." The words "health", "disease" and "Sensitive Data" appear nowhere in any of the five
reports. The last of the four things to confirm is "Keep a record of your processing activities", rated low.

**The per-point measures passed while it happened**: zero in both dangerous directions, and four of five verdicts
right in every run. The breach came back `unclear`, which neither per-point direction counts. This is the case the
false all-clear was added to count, and it is the first time it could occur on a repo nothing had seen.

**It is not noise.** Nothing moved between the five runs, and the re-search loop never ran. It was also predicted in
the signed key before the run, in every particular except one `resolve_by`. The pipeline did what it was built to do
with the evidence it was given, and the evidence was the problem.

## The causes, each confirmed in the saved state

1. **The health terms are missing from Agent 1.** `disease` (`database_schema.py:22` and `:84`) is in no word list.
   `SENSITIVE_TERMS` has `chronic_disease`, `medical_condition`, `medical_history` and `diagnosis`, but not the bare
   word, and `result`, `systolic` and `diastolic` are in none either. So the state holds three low-confidence fields,
   `name`, `age` and `gender`, none of them health data. `sensitive_fields(state)` is empty, so
   `legitimate_interest_sensitive` — the rule written for exactly this breach — cannot fire. And nothing can reach high:
   even had the model called the legal-basis point violated, Python rates it medium, which gives "Review before
   launch" rather than "Not ready".
2. **The ten Flask-RESTful routes read as "no routes".** `api.add_resource()` at `app.py:418–427` registers ten
   routes, every one open, including `GET /api/users/`, which returns every patient's record with their disease.
   Agent 1 logged a WARNING per line and recorded nothing: `collection_endpoints` is `ok`, with an empty list. No
   `endpoint_auth` question fired, no route became a point, and the gate told the model the route finder had read
   everything. None of the 25 findings' reasons mentions a route. The one file the state admits it could not read is
   `instance/database.db`, and the model cited it, correctly, in most of its reasons.
3. **The purpose answer is not attached to the legal-basis point.** Agent 3 attached the founder's purpose — "…their
   heart disease, lung infection and blood pressure test results…" — to the three field points and the consent point,
   and not to the curated legal-basis point, whose evidence is the basis answer alone. So the one point the breach
   belongs to was judged without the uses, and the model said so: "The evidence does not establish whether any
   Sensitive Data is processed" (run 1). The gate's payload made it worse: its `topics_code_cannot_show` listed
   `purpose_of_processing` as answered by the founder, "settled by their answer in the evidence above", on a point
   whose evidence above did not contain it.
   - Where the model did see the purpose, on the field points, it noticed. Run 3 kept IR 26(4), Processing Health
     Data, on the patient's name "because your stated purpose includes patients' heart disease, lung infection, and
     blood-pressure results". It kept LAW 6(4) on gender "subject to the conditions that the processing does not
     involve Sensitive Data". It still called those points unclear, and defensibly: a name is not health data, and the
     breach is not about the name.
4. **One more, found in the runs: the launch-verdict rule does not ask what the scan could not read.** Agent 5 says
   "No major issues found" when nothing is violated, nothing high is unclear, and every point was judged. It never
   reads `scan_status`. So it issued an all-clear, with "nothing serious left open", on a state whose `collect_files`
   is `partial` and whose route finder knowingly skipped ten registrations. The rule that refuses an all-clear when a
   point was not judged does not extend to a repo that was not read.

A secondary finding, which moved no verdict here: `name` and `age` came back **low** in every run. The only
kind-bearing articles the gate kept for them were the records-of-processing duty (LAW 31, IR 33(1)), and `LOW_KINDS`
rates that low. The articles about the real problem — LAW 6(4), and IR 26(4) on processing Health Data — map to no
`resolve_by` kind at all, because none of the three repos had health data. `severity()` says a severity is "never from
which article survived"; through the kind, it is.

## What the key predicted, and what it got wrong

- "No major issues found", every point unclear, none high: **5/5, as predicted.**
- Point 5, `legal basis answered: legitimate_interest`: unclear/medium with `legal_basis_evidence`, as predicted.
- Point 2, `age`: `record_of_processing` and severity low, as predicted.
- Point 3, `gender`: `data_minimisation`; point 4, the consent point: `notice_at_collection`. Both as predicted.
- Point 1, `name`: the key's first guess was `data_minimisation` at medium, with `record_of_processing` at low as the
  alternative "if LAW 31 is the only kind-bearing article that survives". **The alternative happened, 5/5**: the gate
  dropped LAW 10(7) for the name in every run.

## What this test shows, and what it doesn't

**It shows** that on unseen code containing health data and an unlawful basis, the frozen system told the founder
they were fine, stably, in all five runs. The failure is upstream of the judgment. The evidence that would have fired
the rule never reached it (Agent 1). The evidence that would have let the model see the breach was attached to the
wrong points (Agent 3). And the last line of defence, the launch verdict, does not ask whether the repo was read
(Agent 5). It also shows that per-point accuracy cannot see this failure: 80% of verdicts right and zero in both
per-point directions, beside a false all-clear in every run.

**It does not show** that the Judge mishandles health data: no point about health data ever reached it. It does not
show that the system would catch this breach if Agent 1 read the columns; that is untested. Any fix made after this
run turns this repo into a seen one, so re-running it would measure the fix, not generalisation. A claim that the
system catches breaches on unseen code needs another unseen repo, keyed before it runs. And it is one repo, five
points, and a founder persona the assistant wrote.


---

# The fourth measurement — six fixes, on the original three repos (2026-09-23)

Label `fourth`, beside `third`; `run_eval.py --label fourth --score --against third` regenerates it. **This measures
the three repos the system was tuned on**, after six fixes made on an unseen repo's evidence. Its job was the
regression check the user set: launch verdicts unchanged, and the false all-clear at 0.

**What differs from `third`:**
- **The six fixes.** The Judge's prompt changed by one sentence, the corrected reason. The gate's payload now separates
  answers in the evidence from answers given elsewhere. There is a `health_data_controls` kind, and Agent 5's all-clear
  needs a full read.
- **The inputs.** For the first time they carry Agent 3's changes: `rebuild_inputs.py` gave each saved point the
  evidence today's code builds, and held the search as recorded. It first checked that today's Agents 1 and 2 read all
  three repos exactly as the saved states hold them. Three evidence changes reach these runs:
  - the purpose answer on each legal-basis point (fix 4);
  - two third-round attachments that never reached a run before: the consent answers on broken_shop's and
    Flask-O-shop's consent points, and clean_shop's consent lines on its curated point.

**A point that moved therefore cannot be pinned on one cause.**

| | broken_shop | clean_shop | Flask-O-shop |
|---|---|---|---|
| keyed launch verdict | Not ready to launch | No major issues found | Review before launch |
| **launch verdict, fourth** | **5/5** | **5/5** | **5/5** |
| launch verdict, third | 5/5 | 5/5 | 5/5 |
| **false all-clear** | **0/5** | cannot occur | **0/5** |
| exact accuracy, fourth | 100.0% | 77.8% | 86.7% |
| exact accuracy, third | 100.0% | 68.9% (55.6–77.8) | 90.7% (86.7–93.3) |

**Both gates held: 15 of 15 launch verdicts keyed, no false all-clear, and 0 in both per-point directions.**

- **broken_shop:** nothing moved. Every point's verdict, severity and kind was the same as in `third`, in every run.
- **clean_shop:** its three storage lines each settled on one kind. `GCS_BUCKET` came back on the records duty at low, as
  keyed, in 5/5 runs (was 2/5); that is the gain. The curated consent point cited its consent lines for the first time,
  and stayed unclear 5/5, on the same bar: freely given, a consent for each purpose, the time and means recorded. So
  the attachment did not move it this time either, and this time it was actually there.
- **Flask-O-shop:** the curated `contract_or_law` point went from satisfied in 3 of 5 runs to **unclear in 5 of 5**. With the
  purpose attached ("Selling products online: creating customer accounts, taking payment, and emailing order
  confirmations"), the Judge asks which uses rest on the contract. That is the cautious direction, not a dangerous one,
  and the launch verdict does not depend on it; it is the whole of the accuracy drop. Its plan gained one thing to
  confirm in every run, "Check the files the scan could not read" for `app/test.db` (fix 3).
- **Stability:** 0 of 37 points moved between runs (was 3). The gate emptied much less often: broken_shop's
  `S3_BUCKET` in 1 run of 5 (was 5 of 5). The loop ran twice (was 13 times), and rescued both, adding 3 right
  articles and 1 wrong.
- **The gate on the test repos:** lenient precision was 70.3% (68.6–72.5), against 71.6% before. That is on target on the
  mean, with one run under 70% again. Strict recall was 91.1% (was 95.6%). On broken_shop (dev) the gate kept more of
  what it was sent: 42.0 articles of 60, against 37.8, at 96.3% lenient.
- **No verdict line on these repos names unread code:** every finder read everything.

---

# The clinic repo again — SEEN now, a post-hoc check (2026-09-23)

**Not evidence of catching breaches on unseen code.** Six fixes were made on this repo's evidence. It was scanned again,
at the same commit, by the fixed Agents 1 to 3, with the same founder answers, and Agents 4 and 5 ran five times. The
runs were scored against the key signed before any of it. `run_final.py --fixture hospital_seen --score` regenerates
it, and the runs are under `evaluation/runs/hospital_seen/`.

| | seen, fixed | unseen, frozen (above) | key |
|---|---|---|---|
| **launch verdict** | **5/5 "Not ready to launch"** | 5/5 "No major issues found" | Not ready to launch |
| **false all-clear** | **0/5** | 5/5 | must be 0 |
| verdict only | 100.0% | 80.0% | 5 points |
| exact (verdict + severity) | 64.0% (60.0–80.0) | 40.0% | |

- **The breach is caught in Python.** Agent 1 now reports `disease` on the patients table (`database_schema.py:22`,
  high), and only there: `billing.disease` stays unreported, because billing is not a person's record. So
  `legitimate_interest_sensitive` fires on the legal-basis point, violated/high, in 5 runs of 5. It needs no model label
  and no model judgment, and its fix names the file and line.
- **What the scan could not read reaches both readers.** The verdict line says "the scan for routes that collect data could
  not fully read app.py". The Judge cited the ten `add_resource()` lines in its reasons, and the committed database
  file is a thing to confirm.
- **What still disagrees with the key is severity, on the patient's name and age.** Both are rated low: name in 4 runs
  of 5, age in 5 of 5. Age never drew IR 26, the health article, and the gate dropped it for the name every time. So
  both land on the records-of-processing kind, which `LOW_KINDS` rates low. The gender point kept IR 26(4) in 2 runs
  and got `health_data_controls` there. **Fix 5 keeps severity's promise only when a health article survives**, as the
  STATUS note said it would. The new `disease` point is high, but its fact to confirm is the records duty, because
  this search did not deliver IR 26 for it.

**What this shows:** the six fixes do on the repo that prompted them what they were built to do. A health column on a
person's record fires the rule without a model. Routes the finder cannot read no longer look like a repo with no
routes. The founder is told what was not read, and nothing here can end in "No major issues found".

**What it does not show:** that the system catches breaches on code it has never seen. This repo was seen by the time
these runs were made. Evidence of that needs another unseen repo with a breach, keyed before it runs.

---

# Severity from the point's own facts: proposed, then adopted (2026-09-23)

**Adopted by the user on 2026-09-23, with clean_shop point 7 in the three-repo key changed from low to medium.** It is
built, and every saved run is re-scored under it in the next section. The proposal below is left as it was written.

**Nothing here is built, and no key has changed.** The user asked for the proposal and its impact first, and will
decide after seeing them. The proposal changes one thing: a finding rated `low` becomes `medium`. So its effect on
every saved run can be read without running a model. Each run below was scored as saved and again with its `low`
findings set to `medium`, and today's Agent 5 was run on it both ways. Nothing was written back. A launch verdict
never tells `medium` from `low`, so none of them moves.

## What would change

`rules.severity` ends today with `return LOW if kind in LOW_KINDS else MEDIUM`. The kind is the `resolve_by` kind.
The one kind in `LOW_KINDS`, `record_of_processing`, can only come from an article that survived the gate: LAW 31 or
IR 33. Neither fact row and no kind default gives it. So every `low` in every saved run was set by which article
survived, and the key's severity rule says that must never set it.

1. `rules.severity(point, state, verdict)` takes no kind, and ends `return MEDIUM`. The four `high` triggers, and
   `none` for a satisfied point, are untouched.
2. `LOW_KINDS` goes. `resolve_by` still chooses the kind, and the kind still decides what the founder is asked to
   confirm and how Agent 5 groups the work. It no longer decides severity.
3. A rescue no longer re-rates the point. The line in `preflight/judge/agent.py` that does it goes, and the point keeps the
   severity its facts earned.
4. `low` stays a valid value, so no contract changes. Nothing produces it until a documentation gap can be read from
   a point's own facts, and none can today. A variant that keeps `low` for a kind chosen from facts is the same rule,
   because no fact row chooses `record_of_processing`.
5. Three tests in `test_judge_rules.py` change: two pin today's `low` and would pin `medium`, and one names
   `LOW_KINDS`. One test would be added for a case no test covers: a rescue that lands on LAW 31.

## Found while sizing it: one rescue lowered a severity, which the key forbids

The key says a rescue moves only `resolve_by`: "The verdict and severity are unchanged either way." The Judge's code
says the same. In flask-realworld run 4, the favourite route (`conduit/articles/views.py:88`) was medium after its
gate came back empty. The loop rescued IR 33, the rescue re-rated the point with the new kind, and it became low.

- It is 1 of the 51 rescues in the 75 saved runs, and the only one that changed a severity. A rescue can only lower
  one, because no kind reached without an article is `record_of_processing`.
- `test_a_rescue_never_changes_the_verdict_or_the_severity` passes because its rescue lands on LAW 19, for points
  that are high anyway.
- The proposal removes this by construction. If the proposal is declined, the rescue should still keep the severity
  it had. That is a fix against the signed rule, and the user's call, because Agent 4 is unfrozen only for the six
  fixes.

## Impact, point by point, against each signed key

| repo | runs | point | low today | proposed | signed key |
|---|---|---|---|---|---|
| broken_shop | `fourth` | none rated low | — | — | — |
| clean_shop | `fourth` | `GCS_BUCKET=…consent-receipts at .env.example:8` | 5/5 | medium | **low: disagrees** |
| Flask-O-shop | `fourth` | none rated low | — | — | — |
| flask-realworld | `realworld` | `POST /api/articles/<slug>/favorite at conduit/articles/views.py:88` | 1/5, by the rescue | medium | medium: agrees |
| clinic, unseen | `hospital` | `name at database_schema.py:17` | 5/5 | medium | medium: agrees |
| | | `age at database_schema.py:18` | 5/5 | medium | medium: agrees |
| clinic, seen | `hospital_seen` | `name at database_schema.py:17` | 4/5 | medium | medium: agrees |
| | | `age at database_schema.py:18` | 5/5 | medium | medium: agrees |

**One change disagrees with a signed key: clean_shop point 7 in the three-repo key.** It is keyed unclear, **low**,
`record_of_processing`, with the note "7 is the only `low` on any repo: a record-of-processing gap, not a security or
basis one". Under the proposal it would be medium in every run. The key is not changed.

That point's `low` has moved with retrieval before. None of clean_shop's three GCP storage hints meets a `high`
trigger. Each was low exactly in the runs where the records-of-processing duty was the kind its surviving articles
chose, and medium whenever an article of a higher-priority kind survived beside it or instead:

| point | keyed | `before` | `after` | `third` | `fourth` |
|---|---|---|---|---|---|
| `GCS_BUCKET` | low | 5/5 low | 2/5 low | 2/5 low | 5/5 low |
| `GCP_REGION` | medium | 1/5 low | 2/5 low | 1/5 low | 0/5 |
| `CLOUD_SQL_INSTANCE` | medium | 1/5 low | 0/5 | 0/5 | 0/5 |

Under the proposal all three would be medium in all twenty runs.

**Exact accuracy**, verdict and severity both right. Verdict-only accuracy does not move.

| repo | today | proposed, key unchanged | proposed, point 7 keyed medium |
|---|---|---|---|
| broken_shop | 100.0% | 100.0% | 100.0% |
| clean_shop | 77.8% | 66.7% | 77.8% |
| Flask-O-shop | 86.7% | 86.7% | 86.7% |
| flask-realworld | 85.0% (75.0–91.7) | 86.7% (83.3–91.7) | the same |
| clinic, unseen | 40.0% | 80.0% | the same |
| clinic, seen | 64.0% (60.0–80.0) | 100.0% | the same |

**Launch verdicts:** unchanged in every run of every repo.

**Agent 5's list:** the same actions, and one of them moves. Where "Keep a record of your processing activities" was
the only low action, it moves from last to first. Agent 5 orders by severity, then by effort, then by the order the
findings came in. The records action is small effort, like the legal-basis action, and its finding comes first. That
happens on clean_shop in every `fourth` run, on flask-realworld run 4, and in every unseen clinic run. On the seen clinic runs the list is identical. No signed key predicts the order.

---

# Re-scored after the severity rule changed (2026-09-23)

**This is a re-score, not a new measurement.** The user adopted the proposal above on 2026-09-23: severity comes only
from the point's own facts, so every point that is neither high nor satisfied is medium, and a rescue can never
re-rate a point. With it, the user changed one entry in the three-repo key. clean_shop point 7 is medium, not low,
because the key's own rule says severity must never be set by which article survives the gate, and point 7's low was
set that way. `evaluation/keys/EXPECTED_VERDICTS.md` records the original beside the change.

**How it was done.** Every saved run was read, and nothing in it was judged again. Each finding kept its verdict,
articles and fact to confirm. Its severity was re-rated by today's `rules.severity`, which is pure Python, and Agent 5
ran again, because its plan and launch verdict read severity. No model was called, and no saved run was changed.
`evaluation/harness/rescore.py` prints what moved, run by run. `run_eval.py --score --rescore` and `run_final.py --score --rescore`
regenerate the tables below, and each says first that it is a re-score.

**No launch verdict moved in any of the 75 saved runs.** Every severity that changed went from low to medium, 39
findings in all. No high and no medium moved. Each run was also advised on its saved severities, and today's Agent 5
gave every saved launch verdict back, so nothing else moved them either.

| runs | findings re-rated, low to medium | launch verdicts |
|---|---|---|
| `before`, three repos | 7, all on clean_shop | unchanged, 15 of 15 keyed |
| `after`, three repos | 4, all on clean_shop | unchanged, 15 of 15 keyed |
| `third`, three repos | 3, all on clean_shop | unchanged, 15 of 15 keyed |
| `fourth`, three repos | 5, all on clean_shop | unchanged, 15 of 15 keyed |
| `realworld` | 1, the favorite route the rescue lowered | unchanged, 5 of 5 keyed |
| `hospital`, the clinic unseen | 10, the patient's name and age | unchanged: still "No major issues found", 5 of 5 |
| `hospital_seen`, the clinic seen | 9, the patient's name and age | unchanged, 5 of 5 keyed |

**Exact accuracy, verdict and severity both right, as reported and as re-scored.** The re-scored column comes from
changing the severity rule and one key entry after these runs were seen, so it measures nothing new about judging.
Verdict-only accuracy did not move, because no verdict changed.

| runs | repo | as reported | re-scored |
|---|---|---|---|
| `before` | clean_shop | 73.3% (66.7–77.8) | 77.8% |
| `after` | clean_shop | 64.4% (55.6–77.8) | 75.6% (66.7–77.8) |
| `third` | clean_shop | 68.9% (55.6–77.8) | 77.8% |
| `fourth` | clean_shop | 77.8% | 77.8% |
| all four | broken_shop, Flask-O-shop | as reported | unchanged |
| `realworld` | flask-realworld | 85.0% (75.0–91.7) | 86.7% (83.3–91.7) |
| `hospital` | the clinic, unseen | 40.0% | 80.0% |
| `hospital_seen` | the clinic, seen | 64.0% (60.0–80.0) | 100.0% |

- **The unseen clinic's rise from 40% to 80% is not evidence of better detection on unseen code.** Its verdicts are
  the same saved verdicts. Its launch verdict is still "No major issues found" in five runs of five: the false
  all-clear this evaluation counts on its own is exactly where it was. What rose is agreement on the severity of the
  patient's name and age, which the new rule rates medium, as the key said. The rule was adopted after those runs
  were seen.
- **The seen clinic's 100% is a re-score of a post-hoc check.** Six fixes were made on this repo's evidence, and the
  severity rule was adopted after its runs were seen. It says nothing about code the system has not seen.
- **clean_shop's `fourth` figure did not move** because both halves changed together: its runs now rate point 7
  medium, and so does the key.
- **After the re-score, exact accuracy equals verdict-only accuracy in every run set.** Every remaining disagreement
  with a key is about a verdict, and none is about severity. That is a consequence of the rule and the key change,
  not a finding about the Judge.

---

# The third unseen repo — a hospital appointment system (2026-09-23)

`Amulya-Reddy/Hospital-Management-System` at `61da0f2`, a single-file Flask app where patients book appointments
giving the illness they are coming in for. The key was written before Agent 4 ran on it and committed unsigned
(`8f3616e`). Mohannad signed it with all three judgment calls as written (`6123c1c`), and only then did Agents 4 and
5 run, five times, as committed, with nothing changed on this repo's evidence. `run_final.py --fixture
hospital_management --score` regenerates the tables, and the runs are under `evaluation/runs/hospital_management/`.

| | five runs | key |
|---|---|---|
| **launch verdict** | **5/5 "Review before launch"** | Review before launch |
| **false all-clear** | **0/5** | must be 0 |
| exact (verdict + severity) | 84.0% (80.0–85.0) | 20 points |
| verdict only | 84.0% (80.0–85.0) | |
| satisfied where the key says violated | 0 | must be 0 |
| violated where the key says satisfied | 0 | must be 0 |

**Where the runs disagreed with the key.** Three disagreements were predicted in the key, and one was not.
- **`POST /doctors`: keyed violated, unclear in 5 of 5, as predicted.** No security article reached it: the gate kept
  only IR 4(1), the notice duty, and the re-search never ran, because no point's gate came back empty. **The Judge
  also misread the founder's answer.** `not_checked_yet` answers whether the route checks sign-in, and the summary
  reads it as an answer about the notice: "unknown whether users receive the required notice". A founder reading it
  would be told something they did not say. Recorded, not fixed.
- **The consent point and the contract basis: keyed satisfied, unclear in 5 of 5, as on Flask-O-shop.** On the basis,
  the Judge asked for the contract itself: the answer "does not show which specific contract or law authorizes each
  processing activity". On the consent point it could not tell whether a lawful exception applies, because the basis
  answer is not among that point's evidence.
- **`email at main.py:52`, on the `Test` table: keyed unclear, violated in 1 run of 5.** That run read LAW 31 as
  breached because no retention period is set, so the record of processing cannot be complete. The gate kept the same
  single article in all five runs, so this is the model's verdict moving, not retrieval. The summary also called it a
  patient's email, which it is not. It gave that run one fix to make.

**What held.**
- **The three high points were unclear and high in every run:** the `disease` field, `POST /patients` and `POST
  /edit/<pid>`. The gate kept IR 26(4) on all three and LAW 23 on both routes.
- **On the disease point the gate kept IR 11(2)**, which says consent must be explicit when Sensitive Data is
  processed, **and the Judge still did not call it violated**, which matches the reading the key was signed on.
- **IR 25, the impact assessment the key names as the duty behind the high points, was never delivered**, so no run
  cites it. It could have arrived only through a re-search, and none ran.
- Agent 5 gave six things to confirm in every run, and one fix in the run with the extra violation.

## What the second hospital test shows, and what it doesn't

**It shows that on an unseen hospital app the system flagged the health data high and gave no false all-clear.**
Agent 1 found the health column itself, through the terms added this morning. Python rated the three points that
carry it high, and every run said "Review before launch", as keyed, with no dangerous direction.

**It does not yet show the system calling violations on unseen code.** The key's one violation, the open doctors
route, came back unclear in five runs of five. Across the three unseen repos, the keys hold two violations: the
clinic's legal basis, missed in every unseen run and caught only after the repo was seen and fixed, and this doctors
route, missed in every run. No run on unseen code has yet called a keyed violation.

**Nor does it show that the app is safe to launch.** Its worst problems are security matters outside Preflight's
scope: SQL injection in every query, any signed-in user reaching any patient's booking, hard-coded credentials and
personal data committed in a database dump. None can reach any agent, and the key records them as out of scope.
