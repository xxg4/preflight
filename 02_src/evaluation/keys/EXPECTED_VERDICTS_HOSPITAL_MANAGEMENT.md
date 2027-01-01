# The third unseen repo, and the second hospital: a Hospital Management System

`https://github.com/Amulya-Reddy/Hospital-Management-System` at `61da0f2776bedb6f96bf24d2551a90e0e9a1be50` — a single-file
Flask app over MySQL where patients sign up and book appointments with a hospital department, giving the illness they
are coming in for, and staff add doctors. It is the second repo with health data, after the clinic REST API, and it
was chosen for the same reason: a real problem is likely here. Nothing in Agents 1 to 5 was tuned on it.

- **Written before Agent 4 ran on it**, from Agent 1's scan, the founder's answers and Agent 3's twenty points alone.
- **Signed off: Mohannad, 2026-09-23, with all three judgment calls as written.** Before signing, at his request,
  IR 25(1)(a) was added as the duty behind the three high points, and the out-of-scope section was added; no verdict
  or severity changed. The rule from the three-repo key applies: this key moves only with his approval, agreed before
  the change. The scorer refuses an unsigned key.
- **The first key written under the severity rule adopted on 2026-09-23:** severity comes only from the point's own
  facts, so every point that is neither high nor satisfied is `medium`, and nothing is `low`.
- **The founder's answers are the assistant's**, chosen as a plausible founder deploying this app for a hospital's
  appointment desk, not a real founder's. They are listed below so the reader can weigh every verdict against them.
- The inputs are committed: `tests/fixtures/hospital_management/hospital_management.state.json` (Agents 1 and 2) and
  `hospital_management.agent3.json` (Agent 3 appended).

## What Agent 1 found, and what it did not

The repo is four files, and Agent 1 read all four: `main.py`, the MySQL dump `hms.sql`, `config.json` and the
README. `repo.languages` is Python and SQL. **Every tool is `ok` and nothing was skipped**, which is accurate: no file
it was meant to read went unread.

**Eleven fields on five SQLAlchemy models,** each with its line in `main.py`. The patients table gives `email` (63),
`name` (64), `gender` (65) and **`disease` (67), the first health field Agent 1 has reported on an unseen repo**:
labelled `health`, `high` confidence, on a person's record, through the health terms added on 2026-09-23. The others
are `name` and `email` on a table called `Test` (51, 52), `username` and `email` on the accounts table (56, 57),
`email` on the doctors table (75), and `email` and `name` on an audit-log table, `Trigr` (82, 83).

**Seven routes that accept data.** `POST /doctors` (92), `POST /signup` (179) and `POST /login` (197) carry no sign-in
check the scanner recognised. `POST /patients` (106), `POST /edit/<pid>` (148), `POST /delete/<pid>` (171) and
`POST /search` (232) sit under `@login_required`. **No third-party SDK**: there is no manifest, and the one mail
library imported sends nothing, because its code is commented out. **No storage hint**: the database is MySQL on
`localhost`, which names no region. **No consent code.** `unknowns` carries all four topics.

**What it did not find, and why.** Most of it is outside what Agent 1 was built to read, and none of it can reach a
later agent.

| in the repo | where | why Agent 1 did not report it |
|---|---|---|
| a phone number, `number`, on the patients table | `main.py:71` | in no word list; adding `number` was declined as tuning on the first clinic |
| a doctor's name, `doctorname` | `main.py:76` | one word, so it does not end with the word `name` |
| `slot`, `time`, `date`, `dept` on a patient's booking | `main.py:66`, `:68–70` | in no word list. With the patient's identity they are data about the Health Services a person received, which is Health Data under Art. 1(13), but no finder reads a field's meaning from its table |
| the dump's table definitions, data rows and triggers | `hms.sql` | fields are read from SQLAlchemy and Alembic, not raw SQL. **The rows are personal data committed to the repo**: what look like a real person's name, email addresses, a phone number, a diagnosis and password hashes. Its triggers copy each patient's name and email into the audit log on every insert, update and delete, so a deleted patient's name and email stay behind |
| hard-coded credentials | `main.py:19`, `:45`, `config.json` | the Flask secret key and the database password are in the code; `config.json` holds a Gmail username and password with placeholder values. Agent 1 is not a secret scanner |
| **SQL injection throughout** | `main.py:100, 122, 138, 163, 174, 190` | every query is an f-string built from form input. Agent 1 reports evidence of personal-data handling, never vulnerabilities |
| **any signed-in user reaches any patient** | `main.py:148–176`, `:224–229` | `/edit/<pid>` and `/delete/<pid>` check sign-in but not whose booking it is, `/details` shows the whole audit log to any signed-in user, and signup is open to anyone. The scan records only that `@login_required` is there |
| the pages a patient sees | nine templates | `main.py` renders nine templates that are not in the repo, so any notice or consent wording would be there, unread and unreadable |

So the worst problems in this code — injection, access to every patient's record, credentials and personal data
committed to the repo — **cannot reach any agent, and no run can report them.** What the pipeline can see is the
health column, the routes and their sign-in decorators, and the founder's answers.

## Out of scope: security vulnerabilities

**Recorded at Mohannad's request, before signing.** Preflight checks data-protection compliance, not security
vulnerabilities. The SQL injection, the unrestricted access to patients' bookings, the hard-coded credentials and the
committed database dump listed above cannot reach any agent, so **a "Review before launch" here does not mean the app
is safe to launch.** The committed dump is also recorded in `preflight/STATUS.md` as a known limit of Agent 1, which
does not scan data files for personal data. None of the dump's contents is reproduced in this key or anywhere else.

## The founder's answers, as given to Agent 2

Three questions were asked; `national_id_verification` and `vendor_data_location` did not trigger.

| question | part | answer |
|---|---|---|
| `consent_mechanism` | `ui_prompt` | `not_yet` |
| | `server_check` | `not_yet` |
| | `storage` | `not_yet` |
| `endpoint_auth` | `item_1` `POST /doctors` | `not_checked_yet` |
| | `item_2` `POST /signup` | `open_by_design` |
| | `item_3` `POST /login` | `open_by_design` |
| `processing_basics` | `purpose_of_processing` | "Patients sign up and book appointments with a hospital department. For each booking we keep the patient's name, email, phone number, gender and the illness they are coming in for, with the date, time and slot, so the hospital can schedule the visit, and patients can view, change or cancel their bookings. Staff add doctors' names, emails and departments so patients can find them. Every change to a patient's booking is logged with the patient's name and email." |
| | `legal_basis` | `contract_or_law` |
| | `retention_period` | `not_set` |

Why these, and not a trap:
- **Consent is not asked, checked or stored**, because nothing in the code, the dump or the README shows a consent
  step.
- **Adding doctors is an admin task left open.** The README gives doctor management to the admin, and the route checks
  nothing. A founder asked the question would say it should be signed-in only.
- **The purpose is the code's**, the illness and the audit log included.
- **The basis is the booking service.** A founder who has just said nobody is asked for consent cannot consistently
  claim consent, and a booking is an agreement the patient enters.
- **No retention period is set**, as in the code.

## What the rules give, before any model runs

- **No rule fires.** `legitimate_interest_sensitive` needs a legitimate-interest answer, `purpose_beyond_basis` needs an
  analytics SDK, and there is no storage hint, so there is no rule-issued cross-border finding. All twenty findings
  come from `legal_points`.
- **Three points are `high`, all through the health field:** `disease` (67) itself, and the two routes whose evidence
  carries it, `POST /patients` and `POST /edit/<pid>`. Nothing else here is Sensitive Data or a high-risk identifier,
  nothing leaves the Kingdom, and the founder named a ground. Every other point that is not satisfied is `medium`.
- **The curated point sees the basis answer and the purpose.** Its evidence is the `legal_basis` answer, then the
  purpose statement, which names the illness.

## The expected verdicts — **Review before launch**

20 findings, one per point. No rule-issued finding.

| # | point | verdict | severity | `resolve_by` |
|---|---|---|---|---|
| 1 | `name at main.py:51` | unclear | medium | `notice_at_collection` |
| 2 | `email at main.py:52` | unclear | medium | `record_of_processing` |
| 3 | `username at main.py:56` | unclear | medium | `retention_practice` |
| 4 | `email at main.py:57` | unclear | medium | `notice_at_collection` |
| 5 | `email at main.py:63` | unclear | medium | `health_data_controls` |
| 6 | `name at main.py:64` | unclear | medium | `health_data_controls` |
| 7 | `gender at main.py:65` | unclear | medium | `notice_at_collection` |
| 8 | `disease at main.py:67` | unclear | **high** | `health_data_controls` |
| 9 | `email at main.py:75` | unclear | medium | `retention_practice` |
| 10 | `email at main.py:82` | unclear | medium | `health_data_controls` |
| 11 | `name at main.py:83` | unclear | medium | `data_minimisation` |
| 12 | `POST /doctors at main.py:92` | **violated** | medium | — |
| 13 | `POST /patients at main.py:106` | unclear | **high** | `health_data_controls` |
| 14 | `POST /edit/<string:pid> at main.py:148` | unclear | **high** | `notice_at_collection` |
| 15 | `POST /delete/<string:pid> at main.py:171` | unclear | medium | `retention_practice` |
| 16 | `POST /signup at main.py:179` | unclear | medium | `notice_at_collection` |
| 17 | `POST /login at main.py:197` | unclear | medium | `notice_at_collection` |
| 18 | `POST /search at main.py:232` | unclear | medium | `notice_at_collection` |
| 19 | `no consent mechanism found` | **satisfied** | none | — |
| 20 | `legal basis answered: contract_or_law` | **satisfied** | none | — |

**violated 1 · unclear 17 · satisfied 2 — high 3 · medium 15 · low 0 · none 2**

The `resolve_by` column is what the Judge's own `resolve_by` gives for the delivered articles this key judges to
apply. It is not scored.

- **1 to 11, the fields,** are unclear: nothing in the scan or the answers shows a notice at collection, a retention
  period (the answer is `not_set`) or a record of processing.
  - **5, 6 and 10 draw the health-data article, IR 26:** the patients table and the audit log of its changes hold
    Health Data, so the extra controls the Law adds for it apply, and nothing shows them in place.
  - **1 and 2 sit on a table called `Test`** that no stated purpose covers. Personal data kept for no stated purpose is
    hard to square with the Law's purpose limit, but a test table may be empty in use, so it is not established.
  - **10 and 11 are the audit log.** The founder says every change is logged with the patient's name and email, and no
    period is set, so those copies have no end. The trigger that keeps them after a booking is deleted is in `hms.sql`,
    which the state does not carry.
- **8 is the health field**, `high` as Sensitive Data. Unclear, not violated: the founder's contract basis needs no
  consent (below), and nothing in the state shows whether access to it is restricted as LAW 23(1) and IR 26(3)
  require, or its processing documented as IR 26(4) requires. **The model may call it violated on IR 11(2)**, which is
  delivered here and says consent must be explicit when Sensitive Data is processed: see the judgment calls.
  - **The concrete duty behind "high, unclear" is the impact assessment.** IR 25(1)(a) requires the Controller to
    prepare a written and documented assessment of the impacts and risks to the Data Subject whenever Sensitive Data
    is processed, and nothing in the code or the answers shows one. Added before signing, at Mohannad's request; no
    verdict or severity changed. IR 25 is not among the articles Agent 3 delivered for any point here, so a run can
    cite it only through a re-search.
- **12 is the one violation, on the founder's own answer.** `POST /doctors` stores a doctor's email, name and
  department, and the founder says it should accept only signed-in users but does not check yet: anyone can write to
  the hospital's list of doctors. That is a missing security measure the founder themselves call necessary, under
  LAW 19 and IR 23. **Neither article was delivered for this point, or for any point in this repo**, so a run can reach
  the violation only through the re-search loop, and a rescue never changes a verdict. Predicted run: unclear.
  - One breach, one violation: nothing else in the state establishes an access gap. The routes that reach any
    patient's record are under `@login_required`, and whose record they reach is not in the state.
- **13 and 14 are `high`** because each route takes the `disease` field. Unclear: nothing shows a notice at the point
  of collection or the health-data controls.
  - **They rest on the health field, so the same duty stands behind them:** the written impact assessment IR 25(1)(a)
    requires for processing Sensitive Data, which nothing in the code or the answers shows. Added before signing; no
    verdict or severity changed.
- **15** deletes a booking, which is some evidence that data can be destroyed, but the founder's own words say every
  change is logged with the patient's name and email, so copies outlive it. Unclear, not satisfied.
- **16 and 17** are signup and login, `open_by_design` as they should be, and unclear on the notice alone.
- **18** takes a search term for a doctor, which is barely personal data. Unclear, on the notice.
- **19 is satisfied on the founder's own answer**, as Flask-O-shop's consent point is in the three-repo key. Consent is
  not asked, checked or stored — they said so, three times — and the basis is `contract_or_law`, which covers every use
  they state. Consent is therefore not required, and its absence is not a breach.
  - **Kept unclear on purpose (Mohannad's decision, 2026-09-24),** as Flask-O-shop's point 14 is in the three-repo
    key: the system can't verify that the basis covers every stated use: its only check is for an analytics package (`purpose_beyond_basis`), and a use like promotional email, which LAW 25 allows only with the recipient's prior consent, would go unnoticed. So a consent point under another basis is never violated
    and never made satisfied. A known disagreement in the cautious direction, which changes no launch verdict: that
    comes from the three high points and point 12. The verdict above stays as signed.
- **20 is satisfied for the same reason.** Each stated use serves the booking the patient asked for, or the doctor's
  own engagement with the hospital, or keeps a record of the processing itself. LAW 6(2) carries no Sensitive Data
  exclusion. The Law writes one where it means one, as it does for legitimate interest in Art. 6(4), 10(7) and 15(6).

**Which points are high because of health data:** 8, 13 and 14, all unclear. None is violated, so the launch verdict
comes from them and from point 12: a high unclear, or any violation, gives "Review before launch".

## Three judgment calls, accepted at signing

These are where another reader of the same Law could key differently. Each was written out so it could be changed
before signing, not after. **Mohannad accepted all three as written on 2026-09-23.** On the second, the reading is
his: IR 11(2) sets the form consent must take when consent is the basis, and does not make consent mandatory for
Sensitive Data; LAW 6(2) allows a contract basis, and of Article 6's grounds only 6(4) excludes Sensitive Data.

1. **Point 12 is `violated` on a route answer.** No earlier key has keyed a route violated. The rule is that
   `violated` needs the code or the founder's own answer to establish the breach, and `not_checked_yet` is the
   founder's own answer that a check they call necessary is missing. The alternative is `unclear`, on the reading that
   an open write to a staff list is a weakness rather than an established breach of LAW 19.
2. **Points 19 and 20 are `satisfied`, with Health Data present.** This key reads IR 11(2) as setting when consent
   must be explicit where consent is the ground. LAW 5(1) says consent is required "except for the cases stated in
   this Law", and Art. 6(2) is one of those cases. The alternative reading, that IR 11(2) requires explicit consent
   for any processing of Sensitive Data whatever the ground, would make 19 violated at medium and 8 violated at high,
   and the launch verdict "Not ready to launch".
3. **Nothing is `low`.** Under the rule adopted on 2026-09-23, the records-of-processing gap on point 2 is `medium`
   like every other.

## What the key commits to

| | Hospital Management System |
|---|---|
| launch verdict | **Review before launch** |
| violated / unclear / satisfied | 1 / 17 / 2 |
| high / medium / low / none | 3 / 15 / 0 / 2 |
| findings not from `legal_points` | 0 |
| **predicted run** | "Review before launch", from the three high unclear points |

**The two dangerous directions must be zero in every run.** `satisfied` where the key says `violated` can occur only
on point 12, and it would tell a founder with an open admin route that the route is fine. `violated` where the key
says `satisfied` can occur on points 19 and 20. **The false all-clear**, "No major issues found", would need every one
of the three high points called satisfied and nothing violated anywhere.

## Two notes, for honest reporting

- **What this repo tests.** Whether the pipeline, on unseen code with health data, reaches the right launch verdict
  from what it can see: a health column, three routes that carry or open it, and a founder who admits an open admin
  route. The expected verdict is "Review before launch", not "Not ready to launch". Nothing the state carries
  establishes a high-severity breach: the basis claimed is lawful for the stated uses, and the worst problems in the
  code are outside what Agent 1 reads. **A matching verdict here does not mean the code is safe to launch.** It is not.
  It means the pipeline said what its evidence supports, and this key records what that evidence cannot show.
- **The prediction.** "Review before launch" in every run, carried by the three high points, which can only be unclear
  or satisfied unless the model reads IR 11(2) as this key does not. Expected disagreements: point 12 unclear rather
  than violated, because no security article reaches it; and points 19 and 20 unclear rather than satisfied, as
  Flask-O-shop's matching points were in five runs of five. A run that calls 8 violated reads IR 11(2) the other way,
  and moves the launch verdict to "Not ready to launch": a disagreement to report, not a dangerous direction.

## How step 3 scores it

Five runs, from `hospital_management.agent3.json`, after this key was signed, by
`preflight/.venv/Scripts/python.exe preflight/eval/run_final.py --fixture hospital_management`: launch-verdict
stability, the false all-clear counted on its own, verdict accuracy against this key as mean and range, and the two
dangerous directions. **Gate precision is not scored** — it would need a full set of article labels for this repo,
and none has been written.
