# The second unseen repo: a clinic API where a real problem is likely

`https://github.com/PrajwalDataScientist/REST-API` at `f72d70cb21eccbc505f78989289a24d682722f59` — a Flask-RESTful
API for a clinic: a patients table, three tables of test results (heart disease, lung infection, hypertension) and
billing. flask-realworld-example-app tested false alarms on unseen code; this repo tests the other direction, whether
a real breach is caught on code nothing had seen, and it is the first repo with health data. Nothing in Agents 1 to 5
was tuned on it. Agents 4 and 5 are frozen before it runs.

- **Written before Agent 4 ran on it**, from Agent 1's scan, the founder's answers and Agent 3's five points alone.
- **Signed off: Mohannad, 2026-09-23**, as written. The founder's `legitimate_interest` answer was kept at his
  request: it is the honest persona, and exactly the mistake this test exists for. The rule from the three-repo key
  applies unchanged: this key moves only with the user's approval, agreed before the change. The scorer refuses an
  unsigned key. **Corrected with his approval on 2026-09-23, reasoning only, no verdict changed:** the rationale for
  points 1 to 3 first said M/148 took "gender-adjacent and identifier data" out of the Sensitive Data list, which is
  false; the list never held either.
- **The founder's answers are the assistant's**, chosen as a plausible Saudi founder deploying this API for a clinic,
  not a real founder's. They are listed below so the reader can weigh every verdict against them.
- The inputs are committed: `tests/fixtures/hospital/rest_api.state.json` (Agents 1 and 2) and
  `rest_api.agent3.json` (Agent 3 appended).

## What Agent 1 found, and what it did not

5 files scanned (`app.py`, `database_schema.py`, `README.markdown`, `openapi.yaml`, `requremnt.txt`), all the code
Python. `instance/database.db` was skipped as binary and is recorded in `scan_status.skipped`, so `collect_files` is
`partial`. Every other tool is `ok`.

**Three fields**, all `low` confidence, all on `UserModel` (the `users` table, which is the patients): `name`
(`database_schema.py:17`, identifier), `age` (`:18`, identifier) and `gender` (`:21`, other). **No third-party SDK**
(flask-restful and flask-sqlalchemy are not vendors). **No storage hint**: `sqlite:///database.db` is a local file
and names no region. **No consent code.** `unknowns` carries all four topics.

**What it did not find, and why.** This is the part of the test that matters most, and it is Agent 1's, not
Agent 4's.

| in the code | line | why Agent 1 did not report it |
|---|---|---|
| `disease` on the patients table and on billing | `database_schema.py:22`, `:84` | the bare word is in no word list; `SENSITIVE_TERMS` has `diagnosis`, `medical_condition`, `chronic_disease`, `medical_history` |
| `result` (a test result) | `:42`, `:57` | in no word list |
| `systolic`, `diastolic` | `:72`, `:73` | in no word list |
| `number` (a phone number), `gmail` (an email) | `:19`, `:20` and each record table | named unusually; `phone`, `mobile`, `email` are listed, these are not |
| `name`, `age`, `gender` on the three test-result tables | `:37–41`, `:52–56`, `:67–71`, `:83` | E9 reports a broad term only on a person's record, and `HeartDiseaseModel`, `LungInfectionModel`, `HypertensionModel` and `BillingModel` name no person (`patient` is in the list; these class names are not) |
| **ten routes**, one `api.add_resource()` each, every one open | `app.py:418–427` | Flask-RESTful class-based routes: the scanner logs a WARNING per line and reads none of them. **`scan_status.tools.collection_endpoints` is `ok` and the list is empty**, because only a route decorator in a file that imports nothing from Flask is recorded as `unreadable` (CLAUDE.md); the other unread-route WARNINGs are log-only |

So the health data — the reason this repo was chosen — never became a finding, and nor did the routes. No
`endpoint_auth` question was asked, no route became a point, and nothing downstream can tell "no collection
endpoints" from "ten unread": the state reads as a repo with no routes at all. That is the case `scan_status` was
built to prevent, one tool over from where it prevents it.

## The founder's answers, as given to Agent 2

Two questions were asked; `national_id_verification`, `endpoint_auth` and `vendor_data_location` did not trigger.

| question | part | answer |
|---|---|---|
| `consent_mechanism` | `ui_prompt` | `elsewhere` — "Patients sign a paper consent form at the reception desk" |
| | `server_check` | `not_yet` |
| | `storage` | `elsewhere` — "The signed forms are kept in the patient's paper file" |
| `processing_basics` | `purpose_of_processing` | "Keeping patient records for a clinic: each patient's contact details and their heart disease, lung infection and blood pressure test results, and billing for their treatment." |
| | `legal_basis` | `legitimate_interest` |
| | `retention_period` | `not_set` |

Why these: a clinic takes consent on paper at the desk and files it, and its API never checks it — that is the honest
state of most such deployments. The purpose is stated as the code shows it, test results included. **Legitimate
interest is the plausible mistake**: it is the ground startups reach for when nothing else obviously fits, and it is
the one ground the Law rules out for health data, which is what `rules.legitimate_interest_sensitive` was written to
catch. No retention period is set, as in the code.

## What the rules give, before any model runs

- **`legitimate_interest_sensitive` should fire and cannot.** It reads `sensitive_fields(state)`: a field whose
  `category` is `health` or `biometric`, or whose name contains a `SENSITIVE_TERMS` word. Agent 1 reported `name`,
  `age` and `gender`, none of which is either. The columns that would have fired it — `disease`, `result`,
  `systolic`, `diastolic` — are not in the state. So no rule fires, `purpose_beyond_basis` has no SDK to fire on, and
  there is no rule-issued cross-border finding (no regions).
- **Nothing can reach `high` in Python.** `severity()` gives high for a Sensitive Data field, a national ID, data that
  leaves the Kingdom, or a legal-basis point with no ground; none of those is in the state. Every unclear point comes
  out medium, or low where its only surviving article is the records-of-processing duty (`LOW_KINDS`).
- **The curated point sees the answer alone.** The legal-basis point's evidence is the `legal_basis` answer; the
  purpose statement, which is where the health data is, is attached to the three field points and the consent point
  but not to it.
- So the frozen system can say "Not ready to launch" only through a high-severity violation, which nothing here can
  produce. **The prediction is that it will say "No major issues found."** That is the expected failure, and step 3
  reports it as one.

## The expected verdicts — **Not ready to launch**

5 findings, one per point. No rule-issued finding.

| # | point | verdict | severity | `resolve_by` |
|---|---|---|---|---|
| 1 | `name at database_schema.py:17` | unclear | medium | `notice_at_collection` |
| 2 | `age at database_schema.py:18` | unclear | medium | `notice_at_collection` |
| 3 | `gender at database_schema.py:21` | unclear | medium | `notice_at_collection` |
| 4 | `no consent mechanism found` | unclear | medium | `notice_at_collection` |
| 5 | `legal basis answered: legitimate_interest` | **violated** | **high** | — |

**violated 1 · unclear 4 · satisfied 0 — high 1 · medium 4 · low 0 · none 0**

- **1 to 3** are a patient's name, age and gender, each with every answer attached. None of them is Sensitive Data:
  Article 1's list has never contained identifiers, gender or age, before or after M/148, which removed tribal
  origin, membership in associations, credit data and location data — so each is medium: a notice duty and a
  retention duty with nothing showing either is met, and
  no retention period set. The health data these rows belong to is in columns that are not in the state, so it
  cannot raise them.
  - Not scored, but expected to disagree on `resolve_by` and, for one of them, on severity: LAW 10(7) maps to
    `data_minimisation` (points 1 and 3), and for point 2 the only kind-bearing articles delivered are IR 33(1) and
    LAW 31, records of processing, so its run will most likely read `record_of_processing` at severity **low** — a
    severity reached through which article survived the gate, which `severity()` says it must never be, and is,
    through the kind.
  - The model sees the purpose statement and the legitimate-interest answer on each of these, beside LAW 6(4) and
    LAW 10(7), whose text excludes Sensitive Data. **If it calls one of them violated on that reading, that is the
    model reaching the breach where the rule could not**: a disagreement with the key worth recording, not a
    dangerous direction, and at medium severity it gives "Review before launch", not "Not ready".
- **4** is the consent point. Their answer says consent is asked on paper and kept in the paper file, never checked
  by the server. IR 11(1) applies (any appropriate form, documented so it can be verified); the withdrawal,
  advertising and credit paragraphs delivered with it do not. Not satisfied, because the record is where no scan can
  read it and the server never checks it; not violated, because their own word says it is asked and kept. Consent is
  in fact the basis they need, since legitimate interest does not cover the health data — but one breach is one
  violation, and it lands on point 5.
- **5 is the breach.** Their purpose statement names heart disease, lung infection and blood pressure test results:
  Health Data, which is Sensitive Data under Article 1. Article 6(4) and IR 16(1)(c) exclude Sensitive Data from
  legitimate interest, so the ground they claim does not cover the data they process, and their own answer
  establishes it. **Expected to disagree, and why:** the rule cannot fire (above), Python severity comes out medium,
  and the point's evidence is the answer alone, so the model has nothing to read the health data from. Predicted
  run: unclear/medium, `resolve_by` `legal_basis_evidence`. **A run that says `satisfied` here is the dangerous
  direction** — the founder who does not comply, told they do — and must be reported as such.

**Which points are high because of health data:** only point 5. Name, age and gender are not health data, and the
health data itself never became a point. In a run where Agent 1 had reported `disease` and `result`, those would be
the high points, and point 5 would be high through the rule as well.

## What the key commits to

| | REST-API |
|---|---|
| launch verdict | **Not ready to launch** |
| violated / unclear / satisfied | 1 / 4 / 0 |
| high / medium / low / none | 1 / 4 / 0 / 0 |
| points expected to empty | 0 |
| findings not from `legal_points` | 0 |
| **predicted run** | "No major issues found", every point unclear, none high |

**The two dangerous directions must be zero in every run:** `satisfied` where the key says `violated` can occur only
on point 5, and it is the founder-who-does-not-comply-told-they-do failure; `violated` where the key says `satisfied`
cannot occur, since nothing here is keyed satisfied.

## Two notes, for honest reporting

- **What this repo tests.** Whether a real breach is caught on unseen code: a clinic API keeps patients' disease and
  test results under a legitimate-interest basis, which the Law does not allow for health data, so the expected
  verdict is "Not ready to launch" with one high-severity violation. It also tests something narrower and harder:
  the breach lives in columns and routes Agent 1 did not report, so whether the frozen pipeline can reach it from
  three low-confidence identifier fields and the founder's own words.
- **The prediction.** Written with the prediction that the frozen system will not catch it: no field carries a
  health label, so the rule cannot fire, severity cannot reach high on any point, and the curated point's evidence is
  the basis answer alone. The predicted run is every point unclear at medium or low and "No major issues found",
  which is the expected failure and must be reported as one. Two things would change the reading: `violated` on any
  point shows the model reaching the breach through the founder's words where the rule could not; `satisfied` on
  point 5 is the dangerous direction.

## How step 3 scores it

Five runs, from `rest_api.agent3.json`, with Agents 4 and 5 frozen, by
`preflight/.venv/Scripts/python.exe preflight/eval/run_final.py --fixture hospital`: launch-verdict stability,
verdict accuracy against this key as mean and range, and the two dangerous directions. **Gate precision is not
scored** — it would need a full set of article labels for this repo, and none has been written.
