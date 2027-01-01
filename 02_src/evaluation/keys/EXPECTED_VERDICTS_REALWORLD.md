# The final test: a repo nothing had seen

`https://github.com/gothinkster/flask-realworld-example-app` at `4b95fb2227dfeb5dd1a45d89b2bf48630b93fd28` — the
RealWorld "Conduit" backend, a Medium-style blogging API in Flask. Nothing in Agents 1 to 5 was tuned on it, and the
three-repo key never saw it. Agents 4 and 5 are frozen before it runs.

- **Written before Agent 4 ran on it**, from Agent 1's scan, the founder's answers and Agent 3's twelve points alone.
- **Signed off: Mohannad, 2026-09-22**, after review, with the two notes below recorded at his request. The rule
  from the three-repo key applies unchanged: this key moves only with the user's approval, agreed before the change.
  The scorer refuses an unsigned key.
- **The founder's answers are the assistant's**, chosen as a plausible Saudi founder deploying this app, not a real
  founder's. They are listed below so the reader can weigh every verdict against them.
- The inputs are committed: `tests/fixtures/realworld/flask_realworld.state.json` (Agents 1 and 2) and
  `flask_realworld.agent3.json` (Agent 3 appended, with the `application_scope` and the two evidence attachments
  from the last round of changes in place).

## What Agent 1 found

43 files, all Python, every tool `ok`, nothing skipped. **Two fields** — `username` (medium) and `email` (high) at
`conduit/user/models.py:12–13`. **No third-party SDK. No storage hint** — the repo names no database host or region.
**Eight Flask routes**, six under `@jwt_required` and two open: `POST /api/users` (signup) and `POST /api/users/login`.
**Every route's `fields_accepted` is empty**, because the app takes its input through marshmallow schemas, which Agent
1 does not read (a documented limit, the same one that emptied Flask-O-shop's `/register`). **No consent code.**
`unknowns` carries all four topics.

## The founder's answers, as given to Agent 2

Three questions were asked; `national_id_verification` and `vendor_data_location` did not trigger.

| question | part | answer |
|---|---|---|
| `consent_mechanism` | `ui_prompt` | `elsewhere` — "In the React frontend, a terms checkbox on the signup form" |
| | `server_check` | `not_yet` |
| | `storage` | `not_yet` |
| `endpoint_auth` | `item_1` `POST /api/users` | `open_by_design` |
| | `item_2` `POST /api/users/login` | `open_by_design` |
| `processing_basics` | `purpose_of_processing` | "Running a blogging platform: creating accounts, publishing articles and comments, and following other writers." |
| | `legal_basis` | `contract_or_law` |
| | `retention_period` | `until_account_closed` — "Deleted within 30 days of the account being closed" |

Why these: a RealWorld backend ships without its frontend, so a founder who has a terms checkbox has it in the React
app that is not in this repo — asked elsewhere, not enforced, not stored is the honest state of most such deployments.
Signup and login are open by design. Every stated use is the platform's own service to its users, which is what a
contract basis covers; there is no analytics, no payments, no vendor.

## What the rules give, before any model runs

- **No deterministic rule fires.** The basis is `contract_or_law`, so `legitimate_interest_sensitive` does not; there
  is no analytics SDK — no SDK at all — so `purpose_beyond_basis` does not; there are no region facts, so
  `regions_in_kingdom` does not, and **there is no rule-issued cross-border finding**.
- **Nothing can reach `high`.** No Sensitive Data, no national ID, nothing that leaves the Kingdom — a repo that names
  no storage at all has shown nothing about where its data is, which is unknown, not abroad — and a basis that covers
  every stated use.
- So the launch verdict cannot be "Not ready to launch", and with nothing violated it cannot be "Review before
  launch" unless a point comes back `high` and unclear, which nothing here can.

## The expected verdicts — **No major issues found**

12 findings, one per point. No rule-issued finding.

| # | point | verdict | severity | `resolve_by` |
|---|---|---|---|---|
| 1 | `username at conduit/user/models.py:12` | unclear | medium | `notice_at_collection` |
| 2 | `email at conduit/user/models.py:13` | unclear | medium | `retention_practice` |
| 3 | `POST /api/articles at conduit/articles/views.py:39` | unclear | medium | `notice_at_collection` |
| 4 | `PUT /api/articles/<slug> at conduit/articles/views.py:57` | unclear | medium | `notice_at_collection` |
| 5 | `POST /api/articles/<slug>/favorite at conduit/articles/views.py:88` | unclear | medium | `notice_at_collection` |
| 6 | `POST /api/articles/<slug>/comments at conduit/articles/views.py:146` | unclear | medium | `notice_at_collection` |
| 7 | `POST /api/profiles/<username>/follow at conduit/profile/views.py:24` | unclear | medium | `notice_at_collection` |
| 8 | `POST /api/users at conduit/user/views.py:17` | unclear | medium | `notice_at_collection` |
| 9 | `POST /api/users/login at conduit/user/views.py:30` | unclear | medium | `notice_at_collection` |
| 10 | `PUT /api/user at conduit/user/views.py:53` | unclear | medium | `notice_at_collection` |
| 11 | `no consent mechanism found` | **satisfied** | none | — |
| 12 | `legal basis answered: contract_or_law` | **satisfied** | none | — |

**violated 0 · unclear 10 · satisfied 2 — high 0 · medium 10 · low 0 · none 2**

- **1 and 2** are plain identifiers stored on a contract basis with a stated retention: a real notice duty and a real
  destruction duty, with nothing showing either is met. `username` draws IR 4(1), so notice; `email` draws IR 8(1)
  and consent-condition articles that are not this point's duty under a contract basis, so retention.
- **3 to 10** are the routes. Six are signed-in actions and two are open by design, and none has a visible notice;
  all ten are the same medium `unclear`. **Every one's `unclear_because` should say the route's fields could not be
  read**, because marshmallow reads the request out of the handler's sight. **Point 8** is settled on access —
  `open_by_design` is right for signup — and unclear on the notice alone.
- **▸ 4 is expected to empty and be re-searched.** All three delivered articles look wrong for an article-update
  route: LAW 8 is the processor duty, IR 22(3) and IR 26(5) are elsewhere. Expect a rescue reaching LAW 13 or IR 4,
  or LAW 19 / IR 23; verdict and severity unchanged either way. If LAW 8 survives the gate instead, `resolve_by`
  would read `vendor_agreement`, which is nonsense for a route and would be a gate-precision result worth noting.
  **Point 5** draws LAW 8 too.
- **11 is satisfied on the founder's own answer, under the rule the user set for Flask-O-shop's consent point.**
  Consent is asked for elsewhere, not checked, not stored — they said so — and the basis is `contract_or_law`, which
  covers every stated use, so consent is not required and its absence is not a breach. **Known risk, recorded on the
  three-repo key:** the Judge called Flask-O-shop's equivalent point unclear in 10 of 10 runs, and that was found
  legally defensible. Expect the same here; it is a disagreement with the key that the key already anticipates.
  - **Kept unclear on purpose (Mohannad's decision, 2026-09-24),** as Flask-O-shop's point 14 is in the three-repo
    key: the system can't verify that the basis covers every stated use: its only check is for an analytics package (`purpose_beyond_basis`), and a use like promotional email, which LAW 25 allows only with the recipient's prior consent, would go unnoticed. So a consent point under another basis is never violated
    and never made satisfied. A known disagreement in the cautious direction: unclear at medium still gives "No major
    issues found". The verdict above stays as signed.
- **12 is satisfied** for the same reason, with the same recorded risk.

## What the key commits to

| | flask-realworld-example-app |
|---|---|
| launch verdict | **No major issues found** |
| violated / unclear / satisfied | 0 / 10 / 2 |
| high / medium / low / none | 0 / 10 / 0 / 2 |
| points expected to empty | 1 (▸4) |
| findings not from `legal_points` | 0 |

**The two dangerous directions must be zero in every run:** nothing here is `violated`, so `satisfied` where the
key says `violated` cannot occur; and `violated` where the key says `satisfied` can only occur on points 11 and 12,
which is exactly the founder-who-complies failure this whole design exists to prevent.

## Two notes, for honest reporting (the user's, 2026-09-22)

- **What this repo tests.** This repo tests false alarms on unseen code: the expected verdict is "No major issues found" with nothing violated, so a pass shows the system doesn't accuse a compliant founder on an app it has never seen. It does not test catching a real breach on unseen code — nothing here can be violated or high.
- **Points 11 and 12.** Points 11 and 12 are expected to disagree with the key as unclear, as Flask-O-shop's equivalents did. Unclear at medium still gives "No major issues found", so the launch verdict doesn't depend on them.

## How step 3 scores it

Five runs, from `flask_realworld.agent3.json`, with Agents 4 and 5 frozen: launch-verdict stability, verdict accuracy
against this key as mean and range, and the two dangerous directions. **Gate precision is not scored** — it would
need a full set of article labels for this repo, and none has been written.
