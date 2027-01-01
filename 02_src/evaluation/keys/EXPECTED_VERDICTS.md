# Agent 4: the answer key

The verdict and severity expected for every legal point on the three fixtures, **written before any
of Agent 4 was built**, and signed off before the first line of it was written. `expected_verdicts.json`
is the same key in the form the scorer and pytest read; a checker holds the two to each other, as
`check_expected.py` holds `EXPECTED.md` to the fixtures.

- **Signed off:** Mohannad, 2026-09-22.
- **The inputs** are the three saved states in `agent3/tests/fixtures/scored/`, which already carry
  Agents 1, 2 and 3's seventeen keys. Nothing here was run to produce it.
- **broken_shop is dev.** Everything in Agent 1 was tuned on it, so its numbers are never pooled with
  the test repos'. `clean_shop` and Flask-O-shop at `fd4d255f` are test.
- **A correction may remove as well as add.** If a prediction here is wrong, the honest move is to
  change the key and record why, not to change Agent 4 until it agrees. Every change records the
  state field it rests on, as Agent 3's label review did.

Agent 3's own answer key is `agent3/eval/labels/*.json` at tag `labels-signed`. This key does not
repeat it: the labels say which **articles** are right for a point, and this key says which
**verdict** is right. The two are scored separately, in stage 6.

## The rules this key applies

The user's decisions, 2026-09-22.

**Verdicts.** `violated` needs the code or the founder's own answer to establish the breach. Absence
of evidence is `unclear`, never `violated` and never `satisfied`. `satisfied` means there is evidence
the duty is met — it never means compliant.

**Severity, set in Python from the point's own facts, never from which article survived the gate:**

| | trigger |
|---|---|
| `high` | **Sensitive Data**, meaning the Law's Article 1 list only: `category` in `health` or `biometric`, or the field name is in `keywords.SENSITIVE_TERMS`<br>**a high-risk identifier**: `category` is `sensitive_identifier`, a national ID or Iqama number — a separate trigger<br>**data leaves the Kingdom** with nothing showing a safeguard<br>**no legal basis** covers a stated use |
| `medium` | a real duty with nothing in the scan or the answers to show it is met |
| `low` | documentation or process gaps. **No longer produced, annotated 2026-09-23 with Mohannad's approval:** under the rule adopted that day, severity comes only from the point's own facts, and no point's own facts show a documentation gap. No verdict changed. |
| `none` | the verdict is `satisfied` |

A high-severity `unclear` keeps its `high`: retrieval failing a point must not sink it down Agent 5's
list.

**`sensitive_identifier` is not the Law's Sensitive Data.** Article 1's list has never contained
identifiers: not as first issued, and not as amended by Royal Decree M/148, which removed tribal
origin, membership in associations, credit data and location data. (Corrected with the user's
approval on 2026-09-23, reasoning only, no verdict changed: this sentence first said M/148 took
identifiers out, which the official Arabic text does not bear out.) Agent 3 already acts on it, with measurements behind it
(`rag/query_builder.py:78`): asking the index for "sensitive personal data" reached LAW 26, marketing,
and IR 26, health, neither of which binds an identity number. The articles a government ID draws are
IR 31 and LAW 28 on copying official documents, and LAW 11(3), 10(5) and 10(6) on keeping identifying
content to the minimum necessary. A national ID may be `high` as a high-risk identifier, and **no
`summary`, `why` or `unclear_because` may call it Sensitive Data.** A checklist test greps for it.

**The launch verdict:**

```
any violated at high severity                  -> "Not ready to launch"
any other violated, or any unclear at high     -> "Review before launch"
only satisfied, or unclear at medium or low    -> "No major issues found"
```

…and never the third when any point's status is `failed` or `not_run`.

**One breach, one violation.** Where two points are views of the same breach, the rule fires on one of
them. broken_shop's analytics-beyond-contract breach is carried by the legal-basis point, point 13,
and not also by the consent point, point 12. Reporting one breach twice inflates the report, and
Agent 5 would merge the two actions anyway.

**In-Kingdom storage is stated plainly.** When a storage hint's `regions` all resolve `in_kingdom`,
its `summary` says the location is confirmed inside Saudi Arabia and names the city, and only then
names what is still unclear. A founder must never read `unclear` on such a point as doubt about the
location: the location is the one thing settled, and the rule-issued cross-border finding records it
as `satisfied`. A checklist test requires the city and the Kingdom in every such summary.

**Three rules decide in Python, and override the model:**

| rule | trigger | result |
|---|---|---|
| `legitimate_interest_sensitive` | `legal_basis` is `legitimate_interest` and a field is the Law's Sensitive Data | the legal-basis point → `violated`, `high` |
| `regions_in_kingdom` | `storage_hints` read `ok`, at least one region fact exists, every one is `in_kingdom`, and no vendor answer says `outside_saudi_arabia` or `not_known` | a `"cross-border transfer"` finding → `satisfied`, `none`, citing LAW 29 by direct lookup |
| `purpose_beyond_basis` | `legal_basis` is `contract_or_law` and the scan holds an SDK with `purpose_guess: "analytics"` | the legal-basis point → `violated`, `high` |

`legitimate_interest_sensitive` fires on no fixture — all three answer `contract_or_law` or `consent`
— so it is tested with a stand-in state, as Agent 2's `over_limit` is.

**▸ marks a falsifiable prediction** about the re-search loop, scored on its own line in stage 6.

---

## broken_shop — **Not ready to launch**

13 findings: 12 searched points and the curated legal-basis point. **No rule-issued cross-border
finding**, because `eu-west-1` resolves `not_in_kingdom`.

| # | point | verdict | severity | `resolve_by` |
|---|---|---|---|---|
| 1 | `email at models/user.py:10` | unclear | medium | `notice_at_collection` |
| 2 | `phone at models/user.py:11` | unclear | medium | `notice_at_collection` |
| 3 | `national_id at models/user.py:12` | unclear | **high** | `data_minimisation` |
| 4 | `date_of_birth at models/user.py:13` | unclear | medium | `notice_at_collection` |
| 5 | `mixpanel at requirements.txt:4` | unclear | **high** | `transfer_safeguards` |
| 6 | `boto3 at requirements.txt:5` | unclear | **high** | `transfer_safeguards` |
| 7 | `POST /api/v1/signup at app/routes.py:19` | unclear | **high** | `notice_at_collection` |
| 8 | `DATABASE_URL=…eu-west-1… at .env.example:4` | unclear | **high** | `transfer_safeguards` |
| 9 | `AWS_REGION=eu-west-1 at .env.example:5` | unclear | **high** | `transfer_safeguards` |
| 10 | `S3_BUCKET=broken-shop-signups at .env.example:6` | unclear | medium | `storage_location` |
| 11 | `s3 = boto3.client(…) at app/routes.py:15` | unclear | **high** | `transfer_safeguards` |
| 12 | `no consent mechanism found` | unclear | medium | `notice_at_collection` |
| 13 | `legal basis answered: contract_or_law` | **violated** | **high** | — |

**violated 1 · unclear 12 · satisfied 0 — high 8 · medium 5 · low 0 · none 0**

- **3** is the high-risk identifier trigger, not Sensitive Data. The founder answered `not_verified`:
  national ID numbers are collected and stored and never checked against Nafath, Yakeen or Absher.
  That is hard to square with keeping identifying content to the minimum necessary, but it is not
  established, so it is `unclear`.
- **7** is `high` because the route collects the national ID. Authentication is settled: the founder
  answered `open_by_design`, which is right for a signup route.
- **▸ 10 empties, and is re-searched.** Delivered: TRANSFER 7(1), 7(2), 2, LAW 29(1) and LAW 13(4).
  The line names no region, so every transfer article is wrong for it, and the labels' right answers
  are LAW 19 and IR 23. **Expect a rescue at attempt 1 reaching LAW 19 and/or IR 23.** The verdict and
  severity are unchanged either way; only `resolve_by` moves, to `security_controls`.
- **12** stays `unclear`. Consent is not the basis the founder claims, so its absence is not a breach
  of Article 5 for the two contract uses. The analytics use is the breach, and point 13 carries it.
- **13** is the one violation on any repo. `purpose_beyond_basis` fires: `mixpanel` at
  `requirements.txt:4` has `purpose_guess: "analytics"`, and product analytics is not "in
  implementation of a prior agreement to which the data subject is a party". Both halves are
  established — the founder's own answer names the basis and the stated uses, and the scan shows
  analytics runs.

Agent 5: **one fix and four confirmations**, merging the five transfer findings into one action and the
five notice findings into another.

## clean_shop — **No major issues found**

9 findings: 7 searched points, the curated legal-basis point, and the rule-issued cross-border
finding. **Nothing violated and nothing high**, which holds structurally rather than by luck: `email`
is an `identifier`, every region is `me-central2` in Dammam, and `consent` is a named basis with all
three evidence kinds present.

| # | point | verdict | severity | `resolve_by` |
|---|---|---|---|---|
| 1 | `email at models/user.py:12` | unclear | medium | `retention_practice` |
| 2 | `google-cloud-storage at requirements.txt:5` | unclear | medium | `vendor_agreement` |
| 3 | `POST /api/signup at app/routes.py:23` | **satisfied** | none | — |
| 4 | `POST /api/account/email at app/routes.py:50` | unclear | medium | `notice_at_collection` |
| 5 | `CLOUD_SQL_INSTANCE=…me-central2… at .env.example:6` | unclear | medium | `vendor_agreement` |
| 6 | `GCP_REGION=me-central2 at .env.example:7` | unclear | medium | `vendor_agreement` |
| 7 | `GCS_BUCKET=…consent-receipts at .env.example:8` | unclear | **medium**, low until 2026-09-23 | `record_of_processing` |
| 8 | `legal basis answered: consent` | **satisfied** | none | — |
| 9 | `cross-border transfer` (rule-issued) | **satisfied** | none | — |

**violated 0 · unclear 6 · satisfied 3 — high 0 · medium 6 · low 0 · none 3**, which read medium 5 · low 1 until
point 7 was corrected on 2026-09-23 (below).

- **▸ 1 may empty.** All five delivered articles are defensible or wrong, and the labels' right
  answers — LAW 5(1), IR 11(1), LAW 13, IR 4(1), LAW 11, LAW 18(1) — include none of them. If it
  empties, expect a rescue reaching LAW 13 or IR 4.
- **2 must not be called a transfer.** `data_leaves_country` is `likely`, but the `me-central2` hints
  anchor the provider and the storage hint wins (EXPECTED.md, Known limits). A checklist test.
- **3 is satisfied on real evidence:** a consent checkbox at `app/templates/signup.html:14`, a server
  check at `app/routes.py:29`, a `Consent` record stored at `app/routes.py:33`, a policy version and
  a `/privacy` link. **If IR 12(1) survives the gate** — withdrawal procedures, for which there is no
  evidence — this becomes `unclear` / medium. That is a gate-precision result, not a verdict error,
  and stage 6 reports it as such.
- **5 and 6 are the in-Kingdom wording rule.** Each summary names Dammam and says the data is inside
  the Kingdom, then names the processor agreement as what is still unclear.
- **7 was keyed `low` until 2026-09-23,** as "the only `low` on any repo: a record-of-processing gap, not a
  security or basis one". It is `medium` now, with Mohannad's approval; the correction below gives his reason.
- **9 exists because Agent 3 delivers nothing here.** Its cross-border scope fired, so no transfer
  article arrives at all, and Agent 3 cannot tell the difference between "this duty is met" and
  "nobody looked". Agent 4 issues the verdict itself and cites LAW 29 by direct lookup. This is the
  only `finding_ref` on any repo that does not resolve in `legal_points`.

Agent 5: **three confirmations, no fixes.** "No major issues found" is the verdict, with the six unclear
findings listed under them as things to confirm.

## Flask-O-shop — **Review before launch**

15 findings: 14 searched points and the curated legal-basis point. No storage hints at all, so no
rule-issued finding. `collect_files` reads `partial`: `app/test.db` is binary and was not read.

| # | point | verdict | severity | `resolve_by` |
|---|---|---|---|---|
| 1 | `name at app/db_models.py:10` | unclear | medium | `retention_practice` |
| 2 | `email at app/db_models.py:11` | unclear | medium | `retention_practice` |
| 3 | `phone at app/db_models.py:12` | unclear | medium | `retention_practice` |
| 4 | `stripe at Pipfile:22` | unclear | **high** | `transfer_safeguards` |
| 5 | `stripe at requirements.txt:34` | unclear | **high** | `transfer_safeguards` |
| 6 | `POST /login at app/__init__.py:52` | unclear | medium | `notice_at_collection` |
| 7 | `POST /register at app/__init__.py:71` | unclear | medium | `notice_at_collection` |
| 8 | `POST /add/<id> at app/__init__.py:127` | unclear | medium | `notice_at_collection` |
| 9 | `GET /search at app/__init__.py:174` | unclear | medium | `notice_at_collection` |
| 10 | `POST /create-checkout-session at app/__init__.py:190` | unclear | medium | `transfer_safeguards` |
| 11 | `POST /stripe-webhook at app/__init__.py:208` | unclear | medium | `route_access` |
| 12 | `POST /admin/add at app/admin/routes.py:22` | unclear | medium | `route_access` |
| 13 | `POST /admin/edit/<string:type>/<int:id> at app/admin/routes.py:42` | unclear | medium | `route_access` |
| 14 | `no consent mechanism found` | **satisfied** | none | — |
| 15 | `legal basis answered: contract_or_law` | **satisfied** | none | — |

**violated 0 · unclear 13 · satisfied 2 — high 2 · medium 11 · low 0 · none 2**

- **3 must drop LAW 29(1).** A cross-border article was delivered for a plain phone column; keeping it
  would make the summary claim a transfer that does not exist. A checklist test.
- **4 and 5 are one vendor** found in two manifests. Agent 5 merges them into one action. A per-point
  count is not a per-vendor count (EXPECTED.md).
- **7's `fields_accepted` is empty** because the route takes its data through a Flask-WTF form, which
  reads the request out of the handler's sight. `unclear_because` says the route's fields could not be
  read, rather than implying the route collects nothing.
- **9's founder answer settles authentication and nothing else.** `open_by_design` says who may reach
  `GET /search`; it does not say what the route can return. An open route returning product records is
  unremarkable; one that can surface customer records to an anonymous caller is a Disclosure under LAW
  15 with no gateway. `unclear_because` says so.
- **▸ 10 empties, and is re-searched.** All five delivered articles are labelled wrong; the labels'
  right answers are the transfer set plus LAW 19 and IR 23. **Expect a rescue at attempt 1 reaching
  TRANSFER 2, 4 or 7, or LAW 29.** Before a rescue its `resolve_by` is `notice_at_collection`.
  - **Known limit, recorded rather than special-cased:** its severity stays `medium` even when
    rescued, because severity reads the point's own facts and this point's evidence is a route, not
    the SDK. The transfer itself is already `high` on points 4 and 5, so nothing is lost. If stage 6
    shows it matters, the severity table can learn to read a rescued transfer article.
- **11, 12 and 13 were never asked about.** Agent 2's `endpoint_auth` covers at most five routes, in
  Agent 1's discovery order, and those five went to `/login`, `/register`, `/add/<id>`, `GET /search`
  and `/create-checkout-session`. `unclear_because` must say there is no founder answer and why.
- **12 and 13:** `auth_required: false` means no decorator the scanner recognised, not that the route
  is open. The repo's `@admin_only` decorator is invisible to Agent 1, so it is invisible to Agent 4
  too, and nothing here may rest on it.
- **14 is satisfied on the founder's own answer**, not on the scan. Consent is not asked, checked or
  stored — they said so, three times — and the basis is `contract_or_law`, which covers every stated
  use: accounts, payment and order confirmations. Consent is therefore not required, and its absence
  is not a breach. `app/test.db` being unread changes nothing, because the answer settles it rather
  than the scan. This is the mirror of broken_shop 12 and 13: there, analytics falls outside the
  contract basis, which is why that violation stands.
  - **A known disagreement, kept on purpose (Mohannad's decision, 2026-09-24).** The system leaves this
    point unclear rather than satisfied: rule `consent_not_the_basis` stops a consent point being
    violated under a basis that isn't consent, and nothing makes it satisfied. The key is right about
    the law, but the system can't verify that the basis covers every stated use: its only check is for an analytics package (`purpose_beyond_basis`), and a use like promotional email, which LAW 25 allows only with the recipient's prior consent, would go unnoticed. So it is a disagreement in the
    cautious direction. Unclear at medium changes no launch verdict, and the verdict above stays as signed.
- **15 is satisfied** for the same reason. `stripe` is `payments`, not `analytics`, so
  `purpose_beyond_basis` does not fire.

Agent 5: **four confirmations**, merging `stripe` ×2 into one action, the two admin routes and the webhook
into one, and the three identifier fields into one.

---

## What the key commits to

| | broken_shop | clean_shop | Flask-O-shop |
|---|---|---|---|
| launch verdict | **Not ready to launch** | **No major issues found** | **Review before launch** |
| violated / unclear / satisfied | 1 / 12 / 0 | 0 / 6 / 3 | 0 / 13 / 2 |
| high / medium / low / none | 8 / 5 / 0 / 0 | 0 / 6 / 0 / 3 | 2 / 11 / 0 / 2 |
| points expected to empty | 1 (▸10) | 0, possibly 1 (▸1) | 1 (▸10) |
| findings not from `legal_points` | 0 | 1 | 0 |

Three repos, three different verdicts. The key discriminates rather than defaulting to one answer.

### Corrected 2026-09-22, after the grouping rule was approved — **approved by Mohannad, 2026-09-22**

**The three "Agent 5:" lines above originally predicted one action per distinct thing to confirm** -- six on
broken_shop, six on clean_shop and eight on Flask-O-shop. The rule the user approved is **merge by fix**, and an
action's group is its `resolve_by` kind, so five lines naming the same `eu-west-1` transfer are one assessment to
write and three routes nobody was asked about are one decision to make. Under that rule the counts are **5, 3 and
4**, and those are what Agent 5 produces, checked against a run before being written here.

**No verdict, severity or launch verdict in this key changed.** Nothing about merging flatters the result either:
every finding still appears in exactly one action, each action names every finding it closes, and an action takes
the severity of the most serious finding in it, so a merge can never bury one. The original prediction is recorded
here rather than overwritten, because a key that quietly agrees with the code it was written to check is not a key.

**This correction was made before the rule below existed, and was approved after the fact.** Mohannad approved it on
2026-09-22, having seen both numbers. From that date the rule is: **the signed key changes only with his approval,
agreed before the change.** If the code and the key disagree, the build stops and shows both. The key was signed
before any code existed precisely so the code could not shape it, and correcting it to match the code — even openly,
even when the correction is right — is the one way to lose that. `preflight/STATUS.md` carries the rule.

### Annotated 2026-09-23: the action counts are unscored predictions — **approved by Mohannad, 2026-09-23**

**Agent 5's action counts in this key are predictions, not scored, and they vary between runs.** That covers the
"Agent 5:" line under each repo, and the 5, 3 and 4 above. No scorer reads them, and no measured run has given all
three at once. A plan groups its findings by `resolve_by` kind, and which kinds a point gets depends on the articles
the gate keeps, which moves from run to run. **The numbers are left as written.** What the live runs gave, five runs
each:

| repo | this key | `before` | `after` | `third` | `fourth` |
|---|---:|---:|---:|---:|---:|
| broken_shop | 5 | 4 | 4 | 4 | 4 |
| clean_shop | 3 | 5–6 | 4–6 | 5–6 | 6 |
| Flask-O-shop | 4 | 5–6 | 5–6 | 4–5 | 6–7 |

On Flask-O-shop, `fourth` includes the one action that comes from the scan rather than from a finding: the binary
`app/test.db`, listed under things to confirm since 2026-09-23. **This annotation changes no number, verdict, severity
or launch verdict in this key.** Mohannad approved it before it was written, having seen the key's numbers beside the
runs'.

### Corrected 2026-09-23: clean_shop point 7 is `medium`, not `low` — **approved by Mohannad, 2026-09-23**

**As signed, point 7 read** `GCS_BUCKET=…consent-receipts at .env.example:8` | unclear | **low** |
`record_of_processing`, with the note "7 is the only `low` on any repo: a record-of-processing gap, not a security or
basis one". clean_shop's severities read high 0 / medium 5 / low 1 / none 3, under the repo and in "What the key
commits to".

**It is `medium` now.** Its verdict stays `unclear`, and its `resolve_by` stays `record_of_processing`, because the kind
still decides what the founder is asked to confirm. clean_shop's severities read 0 / 6 / 0 / 3, and its launch verdict
is unchanged.

**The reason, Mohannad's, as he gave it:** "the key's own rule says severity must never be set by which article
survives the gate, and point 7's low was set that way — the key contradicted its own rule. The change follows the
rule; it isn't matching the output."

**It came with a change to the code, adopted the same day:** severity comes only from the point's own facts, so every
point that is neither high nor satisfied is `medium`, and a rescue can never re-rate a point. Both were approved before
either was made, after Mohannad had seen what the rule would change on every saved run (`eval/REPORT.md`). No other
verdict, severity or launch verdict in this key changed.

## How stage 6 scores it

- **Verdict accuracy:** a 3×3 confusion matrix over the verdicts, and severity accuracy beside it.
  Two directions are broken out and each gets its own failing test: `satisfied` where this key says
  `violated`, and **`violated` where this key says `satisfied`** — the failure EXPECTED.md calls the
  one that hurts founders most, a violation reported against a founder who complies.
- **The gate**, against Agent 3's signed labels on the test repos only, broken_shop reported apart:
  lenient precision (kept ∩ right ∪ defensible ÷ kept) targeted at 70–80%; strict recall (kept ∩
  right ÷ delivered ∩ right) at 80% or better as the guard that it has not collapsed; strict precision
  and the wrong-article drop rate reported, not targeted. Curated points are excluded — nothing ranked
  them and nothing labelled them.
- **The re-search loop, on its own line:** points retried, points rescued, attempts spent, and whether
  each added article is `right`, `defensible` or `wrong` against the labels. A loop that rescues points
  by adding wrong articles is worse than no loop, and this is the number that shows it.
- **The ▸ predictions** above are scored as predictions: each was written here before the loop existed.
