# Expected questions

Answer key for Agent 2, the Clarifying Questions Agent. It uses Agent 1's three fixtures, scanned by `scan_repo`, and Agent 2's contract, approved on 2026-09-18. Agent 1's answer key is `EXPECTED.md`.

- `generate_questions(state)` is measured against the three fixture sections below.
- `process_answers(state, answers)` and `run_questions.py` are measured against **Answers**, at the end.
- Every text, citation and pointer below was derived by hand from the fixtures' scans and the approved wording. None was produced by Agent 2's code.

## Conventions

| Item | Rule |
|---|---|
| The scan | `scan_repo(fixture)`, offline. Without `OPENAI_API_KEY` every label is `""`, and no trigger reads a label, so these results hold with and without a key |
| `questions` | Exactly the questions listed, in the order listed |
| `question_status` | All five ids, in this order: `national_id_verification`, `consent_mechanism`, `endpoint_auth`, `vendor_data_location`, `processing_basics` |
| A pointer | `{key, index, source, line}`. `state[key][index]` is the finding; for `consent_signals.evidence` it's `state["consent_signals"]["evidence"][index]` |
| `{c}` | `source:line` |
| Options | By their set's name below. A part lists its set's options in the set's order |

## Option sets

| Set | Options, in order: `value` "label" (detail) |
|---|---|
| verification | `nafath` "Nafath" · `yakeen` "Yakeen" · `absher` "Absher" · `kyc_provider` "A KYC provider" ("Which provider?") · `another_way` "Another way" ("How?") · `not_verified` "We don't verify them" |
| asked | `in_code` "In our app or website" ("Which file?") · `elsewhere` "Somewhere else" ("Where?") · `not_yet` "People aren't asked yet" |
| checked | `in_code` "In our server code" ("Which file or function?") · `elsewhere` "Outside this codebase" ("Where, for example a gateway or a consent platform?") · `not_yet` "It isn't checked yet" |
| stored | `in_code` "In our database or storage" ("Which table, file or bucket?") · `elsewhere` "Outside this codebase" ("Where, for example a consent platform?") · `not_yet` "It isn't stored yet" |
| route | `open_by_design` "Open by design" · `checked_elsewhere` "Signed-in users only, checked where the scan couldn't see" ("Where, for example a before_request hook, inside the handler, or a gateway?") · `not_checked_yet` "Should be signed-in users only, but it isn't checked yet" |
| vendor | `in_saudi_arabia` "In Saudi Arabia" · `outside_saudi_arabia` "Outside Saudi Arabia" ("Where, if you know?") · `no_personal_data` "We don't send it personal data" · `not_known` "We don't know" |
| basis | `consent` "We asked for and got the user's explicit consent" · `contract_or_law` "It's necessary to fulfil a contract with the user, or required by another law" · `users_interest` "It serves the user's own interest and we couldn't reasonably reach them to ask first" ("What evidence do you keep that it served the user's interest and that they couldn't be reached?") · `legitimate_interest` "It's a legitimate business interest of ours" · `public_entity` "We're a public entity acting for security or judicial reasons" · `none_apply` "None of these apply" · `not_sure` "We're not sure" |
| retention | `until_account_closed` "Until the person closes their account" ("How soon after that is it deleted?") · `fixed_period` "For a fixed period" ("How long, counted from when?") · `another_law` "As long as another law requires" ("Which law?") · `not_set` "No period is set yet" |

An option with no detail has `detail: ""`.

## The clean-fixture standard

- **The same exactness as Agent 1's gate.** Any difference from this key fails the suite: an extra or missing question, an extra part, a changed option, citation or text, or a changed `question_status`.
- **A different zero.** A question isn't an accusation, and `processing_basics` is owed to every founder. So a clean fixture is measured by its required questions: clean_shop 1, clean_shop_js 1 and broken_shop 4, out of totals of 2, 2 and 5.
- **A false alarm on a clean fixture** is a question that does any of these:
  - triggers when its trigger doesn't really hold;
  - cites a line that isn't its evidence;
  - reads as though the founder hasn't complied;
  - offers no answer a compliant founder could give.

  The last point is tested: each clean fixture's section names the answer that settles each of its questions.

## The parts every question of a kind has

| Question | Parts: `id` · `about` · `prompt` · `type` · options |
|---|---|
| `national_id_verification` | `answer` · none · `""` · choice · verification |
| `consent_mechanism` | One per missing kind, in this order: `ui_prompt` · none · "Where are people asked for consent?" · choice · asked. `server_check` · none · "Where is that consent checked on the server?" · choice · checked. `storage` · none · "Where is the record stored?" · choice · stored |
| `endpoint_auth` | `item_1` to `item_5` · the route's pointer · "{route} ({c})" · choice · route |
| `vendor_data_location` | `item_1` to `item_5` · the SDK's pointer · "{package} ({c})" · choice · vendor |
| `processing_basics` | `purpose_of_processing` · none · "What is it used for? Name each use." · text · none. `legal_basis` · none · "Which legal basis do you rely on to process it?" · choice · basis, all seven on every repo. `retention_period` · none · "How long do you keep it?" · choice · retention |

## The reasons

| Question | `why_asked.reason` |
|---|---|
| `national_id_verification` | The scan can't see identity checks made through Nafath, Yakeen, Absher or a KYC provider: none publishes a package or host to look for. |
| `consent_mechanism`, read incomplete | The scan couldn't read every file consent code could be in. |
| `consent_mechanism`, nothing found | The scan found no consent code in the files it read. |
| `consent_mechanism`, a kind missing | The scan recognises consent checks and records only in some shapes of code, so a line it didn't find may be one it couldn't read. |
| `endpoint_auth` | The scan recognises a sign-in check only as an auth decorator placed under the route decorator. |
| `vendor_data_location` | Where a service keeps data isn't written in code, and no storage setting in this repo places these services' data. |
| `processing_basics` | No code can show these, so the scan always leaves them to you. |

---

## broken_shop

**Five questions, all asked:** the four required and `processing_basics`.

### `national_id_verification`

| Key | Expected |
|---|---|
| `text` | You collect national ID or Iqama numbers at models/user.py:12 and app/routes.py:19. Do you verify them with Nafath, Yakeen, Absher or a KYC provider? |
| `evidence` | `personal_data_fields` 2 (`models/user.py`, 12) · `collection_endpoints` 0 (`app/routes.py`, 19) |

### `consent_mechanism`

| Key | Expected |
|---|---|
| `text` | We couldn't find consent code in this repo, and your app stores email (models/user.py:10), phone (models/user.py:11), national_id (models/user.py:12) and date_of_birth (models/user.py:13). Where are people asked for consent, where is that consent checked on the server, and where is the record stored? |
| reason | nothing found: `found` is false, and every tool read `ok` |
| `evidence` | `personal_data_fields` 0 (`models/user.py`, 10), 1 (11), 2 (12), 3 (13) |
| parts | `ui_prompt`, `server_check`, `storage` |

### `endpoint_auth`

| Key | Expected |
|---|---|
| `text` | These routes accept data, and we couldn't see a sign-in check on them: POST /api/v1/signup (app/routes.py:19). Routes such as signup and login are often open by design. Should any of them accept only signed-in users, and if so, where is that checked, for example in a before_request hook, inside the handler, or at a gateway? |
| `evidence` | `collection_endpoints` 0 (`app/routes.py`, 19) |
| parts | `item_1`, about `collection_endpoints` 0, prompt "POST /api/v1/signup (app/routes.py:19)" |

### `vendor_data_location`

| Key | Expected |
|---|---|
| `text` | Your app uses these third-party services, and we couldn't see where they keep the data it sends them: mixpanel (requirements.txt:4). Where does each of them keep that data? |
| `evidence` | `third_party_sdks` 0 (`requirements.txt`, 4) |
| parts | `item_1`, about `third_party_sdks` 0, prompt "mixpanel (requirements.txt:4)" |

### `processing_basics`

| Key | Expected |
|---|---|
| `text` | Your app stores email (models/user.py:10), phone (models/user.py:11), national_id (models/user.py:12) and date_of_birth (models/user.py:13). Code can't show what this data is used for, the legal basis for processing it, or how long it's kept. |
| `evidence` | `personal_data_fields` 0, 1, 2, 3 (`models/user.py`, 10–13) |
| parts | `purpose_of_processing`, `legal_basis` (all seven), `retention_period` |

### Must not appear

| What | Why |
|---|---|
| `boto3` in the vendor question | `storage_hints` 0, 1 and 3 name AWS on their own lines, with region `eu-west-1`. `storage_hints` 2, `S3_BUCKET=broken-shop-signups`, places nothing |
| `legitimate_interest` missing from `legal_basis` | All seven options are offered on every repo |
| Any status but `asked` | Five questions fit the limit of five |

---

## clean_shop

**Two questions:** `endpoint_auth` and `processing_basics`.

### `endpoint_auth`

| Key | Expected |
|---|---|
| `text` | These routes accept data, and we couldn't see a sign-in check on them: POST /api/signup (app/routes.py:23). Routes such as signup and login are often open by design. Should any of them accept only signed-in users, and if so, where is that checked, for example in a before_request hook, inside the handler, or at a gateway? |
| `evidence` | `collection_endpoints` 0 (`app/routes.py`, 23) |
| parts | `item_1`, about `collection_endpoints` 0, prompt "POST /api/signup (app/routes.py:23)" |

### `processing_basics`

| Key | Expected |
|---|---|
| `text` | Your app stores email (models/user.py:12). Code can't show what this data is used for, the legal basis for processing it, or how long it's kept. |
| `evidence` | `personal_data_fields` 0 (`models/user.py`, 12) |
| parts | `purpose_of_processing`, `legal_basis` (all seven), `retention_period` |

### `question_status`

`national_id_verification` `not_triggered` · `consent_mechanism` `not_triggered` · `endpoint_auth` `asked` · `vendor_data_location` `not_triggered` · `processing_basics` `asked`

### The clean_shop gate

The suite fails if clean_shop's questions differ in any way from the two above, or if any of the following appears.

| What | Why |
|---|---|
| A national ID question | Its only field is `email` |
| A consent question | Its evidence has all three of `ui_prompt`, `server_check` and `storage`, and every tool read `ok` |
| A vendor question | `google-cloud-storage` is anchored: `storage_hints` 0 and 1 resolve `me-central2` to Google Cloud on their own lines |
| `POST /api/account/email` in the auth question | Its `auth_required` is `true` (`@login_required`, line 51) |

**What settles each question for a compliant founder:**
- `open_by_design` for `POST /api/signup`;
- `consent` for `legal_basis`;
- `fixed_period` or `until_account_closed` for `retention_period`.

---

## clean_shop_js

**Two questions:** `consent_mechanism` and `processing_basics`.

### `consent_mechanism`

| Key | Expected |
|---|---|
| `text` | Your code asks for consent at components/SignupForm.tsx:6 and checks it on the server at app/api/signup/route.ts:8. Where is the record stored? |
| reason | a kind missing: `found` is true, the read was complete, and there's no `storage` line |
| `evidence` | `consent_signals.evidence` 3 (`components/SignupForm.tsx`, 6) · `consent_signals.evidence` 0 (`app/api/signup/route.ts`, 8) |
| parts | `storage` |

### `processing_basics`

| Key | Expected |
|---|---|
| `text` | Your form at components/SignupForm.tsx:6 asks people for consent. Code can't show what the form's data is used for, the legal basis for processing it, or how long it's kept. |
| `evidence` | `consent_signals.evidence` 3 (`components/SignupForm.tsx`, 6) |
| parts | `purpose_of_processing`, `legal_basis` (all seven), `retention_period` |

### `question_status`

`national_id_verification` `not_triggered` · `consent_mechanism` `asked` · `endpoint_auth` `not_triggered` · `vendor_data_location` `not_triggered` · `processing_basics` `asked`

### The clean_shop_js gate

The clean_shop gate applies in full.

| What | Why |
|---|---|
| A national ID question | fields.py reads no SQL, so no field exists to trigger it (team decision A) |
| An auth question | endpoints.py reads no Next.js route |
| A vendor question | No SDK is reported |
| A consent part for `ui_prompt` or `server_check` | Both kinds are in the evidence |

**What settles the consent question for a compliant founder:** `in_code`, naming `db/migrations/001_consents.sql`.

---

## Answers

### broken_shop, end to end

The founder runs `run_questions.py` on broken_shop and types these lines, in order. A number picks an option, words answer a detail or a text part, and an empty line skips:

| Part | Typed | Recorded |
|---|---|---|
| `national_id_verification` · `answer` | `6` | `not_verified` |
| `consent_mechanism` · `ui_prompt`, `server_check`, `storage` | `3`, `3`, `3` | `not_yet` each |
| `endpoint_auth` · `item_1` | `1` | `open_by_design` |
| `vendor_data_location` · `item_1` | `2`, then `United States, Mixpanel's default` | `outside_saudi_arabia`, with those words |
| `processing_basics` · `purpose_of_processing` | `Creating customer accounts, checking identity before an order ships, and product analytics.` | those words |
| `processing_basics` · `legal_basis` | `2` | `contract_or_law` |
| `processing_basics` · `retention_period` | an empty line | `unanswered` |

- **The saved state:** Agent 1's nine keys, then `questions`, `question_status` and `answers`. The first eleven are exactly what `scan_repo` and `generate_questions` return.
- **`answers`:** one record per asked question, and every part is there, eight `answered` and one `unanswered`.
- **The closing line reads:** `Saved to broken_shop.preflight.json: 5 questions, 8 of 9 parts answered, 1 skipped.`
- **Every part skipped** gives nine `unanswered` parts.

### The rules `process_answers` keeps

- **Every asked part is recorded** as `answered` or `unanswered`. An unanswered part has `choice: ""` and `text: ""`. A skipped part is never guessed at, and never dropped.
- **Anything that fits the questions is taken as given:**
  - "We're not sure";
  - a one-word purpose;
  - words beside a choice whose option asked for none.

  Nothing judges an answer, and nothing is asked again.
- **The founder's words are stripped and passed through `redact()`** as they're recorded. Words of only spaces leave a text part unanswered.
- **A submission that doesn't fit is refused whole, adding nothing.** That means any of these:
  - a question or part that wasn't asked;
  - a choice that isn't one of the part's options;
  - a choice on a text part;
  - words on a choice part without a choice;
  - anything but text;
  - an answer holding keys other than `choice` and `text`.

  The error names the place, never the value.
- **A state without questions is refused, and so is one that already has answers.**

### What `run_questions.py` must do

- **Where the scan comes from:** it scans only through `run_scan.scan_target`. A URL is cloned under run_scan.py's rules, and the command imports no git, process or network module of its own.
- **What's shown:** each question with its reason and the file and line behind it, masked by `redact()`. Options are numbered from 1.
  - **A question resting on exactly the places an earlier one showed points back to it** (the user's request, 2026-09-18). That's presentation only, and the saved state never changes.
    - The fields or routes its text shares with that question become "the four fields listed above".
    - Its places line reads "the same places as question 2".
    - On broken_shop, question 5 reads "Your app stores the four fields listed above. Code can't show …", and its places line is "Found in your code at: the same places as question 2".
    - `clarify/display.py` decides this, and the demo page uses it too.
  - **`--brief`** leaves out each question's "Why we ask" and "Found in your code at" lines, for demos and repeat runs. The answers saved are the same.
- **When a key is read:** only once its question and prompt are on the screen.
  - The prompt goes down stdout after its question's lines, and is flushed before a key is read.
  - `input()` isn't used, because on a console CPython writes its prompt to stderr (`Parser/myreadline.c`).
  - Found in the user's own run on 2026-09-18. A "2" typed while question 3's options drew landed inside option 3, and the "Choose 1-3" prompt never appeared.
  - A key typed while a question draws is still read for that question, and none is lost.
- **What's typed:**
  - an empty line skips;
  - anything but a listed number is asked for again;
  - Arabic-Indic digits count;
  - through a pipe, each typed line is shown after its prompt.
- **Refused:** an existing file (so an earlier run's answers aren't overwritten), a folder that doesn't exist, and a file inside the repo being scanned.
  - **Before the scan** whenever the file's path is known: an explicit `--out`, or a local folder's default name. A refused run costs no scan, no clone and no labelling request (the user's decision, 2026-09-18).
  - **After the clone and before the first question** for a URL's default name, which its clone's folder gives.
- **Every file is created exclusively.** A file that appears at that path while the founder answers is left alone. The state is saved beside it, at the first free name (`broken_shop.preflight-2.json`, then `-3`), and the closing lines say so.
- **Ctrl+C** saves nothing.
- **Encoding:** stdout, stderr and stdin are UTF-8 whatever the console's code page. Arabic typed through a cp1252 pipe is saved as itself, and so is `searched_for`.
  - A byte-order mark at the start of stdin is dropped. PowerShell 5.1 here starts a pipe with one, and ends each line with CRLF.
  - Found on 2026-09-18, when the founder's lines above were piped from PowerShell. Read as part of the first answer, the mark made `6` an invalid choice, and every later answer was recorded one part early: `absher` for `not_verified`.
  - The same lines, piped with the mark and CRLF, must give the table above exactly.
- **Questions that weren't asked** are named in the closing lines, with their status.

## Not covered by these fixtures

These cases are tested with small inline states in `tests/test_clarify_*.py` instead of growing the fixtures:

- **National ID and Iqama names:**
  - matched: `nationalId`, `NATIONAL_ID`, `national-id`, `guardian_national_id`, `national_id_hash`, `nationalIdEncrypted`, `civilRegistryNumber`, `رقم_الهوية`, `iqamaNumber`, `iqama_no`, `رقم_الإقامة`, and `رقم_الهوية_للعميل` (Arabic puts the owner after the thing owned);
  - not matched: `national_id_verified`, `is_national_id`, `national_id_type`, `nid`, `id_number`, `identity_number`, `passport_number`, `nationality`.
- **Consent wording**, for each case not in a fixture:
  - `ui_prompt` alone, which renders STATUS.md's example sentence;
  - `server_check` and `storage` without a `ui_prompt`;
  - `storage` alone;
  - only `other` lines;
  - nothing found, with routes but no stored fields;
  - nothing found with nothing to cite (`no_evidence`);
  - an incomplete read.
- **Long lists:** more than five routes, vendors or cited places. Five are listed with "and N more", five parts, and every item in the evidence. A place cited twice on one line is listed once.
- **Anchoring:**
  - A bucket name alone, a region named only by its Terraform block, and a region for another provider don't anchor `boto3`.
  - A region whose provider can't be told anchors no vendor, `mixpanel` included.
  - A Google Cloud region anchors `firebase`.
- **`processing_basics`:**
  - a column reported twice is named once;
  - routes as the anchor;
  - a topic missing from `unknowns` gets no part;
  - no topic means `not_triggered`;
  - all seven legal-basis options are offered beside a `diagnosis` column labelled `health`.
- **Redaction:**
  - a secret-shaped path is masked in the text and kept exact in the pointer;
  - a secret-shaped field name, and a token in a route, are masked wherever a question quotes them;
  - text a trigger forgot to redact fails that question, and the log names the place, never the value;
  - a tool's error is logged with its secrets masked.
- **The checks:**
  - a pointer fails its question when it doesn't resolve: a moved line, a missing index, a negative index, a list Agent 2 never cites, a part's own pointer;
  - a question not shaped as the contract says fails alone;
  - a tool that raises fails only its own question.
- **The limit:** a fifth required question is `over_limit`, and `processing_basics` is still asked.
- **Refusals:**
  - tracing already on: every status `not_run`, no questions, no tool run;
  - a state that already has questions;
  - a state that isn't Agent 1's.
