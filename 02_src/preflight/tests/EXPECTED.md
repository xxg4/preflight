# Expected scanner output

Answer key for Agent 1, the Repo Scanning Agent. The fixtures live in `preflight/test_repos/`.

- Stage 2 is measured against the **Collector** sections.
- Stage 3 is measured against each finder's section.
- Stage 4 is measured against **LLM labels**, each fixture's **unknowns**, and E10's forced cases. Live labels are checked by hand with `tests/check_live_labels.py` (Conventions, Live labels).
- Stage 6 asserts all of it.

Every `source`, `line` and snippet below has been checked against the fixture files by script.

## Conventions

| Item | Rule |
|---|---|
| `source` | Relative to the fixture root, with forward slashes on every OS: `models/user.py`, never `models\user.py`. |
| `line` | 1-based. `\n`, `\r\n` and `\r` each end one line, the same count Python's `ast` uses. |
| `snippet`, `signal` | The source line, stripped of leading and trailing whitespace, with every secret in it replaced by `[REDACTED]` (see **Redaction**). |
| `repo.path` | The folder passed to `scan_repo`, resolved to an absolute path. It's machine-specific, so it isn't listed. |
| `package` | Lower-case normalised name: `Flask-Login` becomes `flask-login`. |
| Endpoint `line` | The line of the route decorator, not the `def`. |
| `fields_accepted` | Request keys, in the order the handler first reads them. |
| `confidence` | Set by `fields.py` in Python, never by the LLM, using E9. Every expected field in both fixtures can only mean personal data, so all are `high`. |
| `kind` | On each consent evidence item. Set by `consent.py` in Python, never by the LLM, using E5: `ui_prompt`, `server_check`, `storage`, `policy_doc` or `other`. Added to the contract on 2026-09-15, because Agent 4 must tell consent that was asked for from consent the founder can prove (E5). |
| `purpose_guess` | Listed with the SDKs. Taken from the `keywords.py` package dictionary, and only from there. `unknown` is the dictionary's own answer for a listed service outside the five purposes, and it's final: nothing upgrades it, the LLM included (decided 2026-09-16). |
| LLM-assigned | `category`, `data_leaves_country`, `implication`. Listed under **LLM labels**; offline tests don't assert their values. Finders return them as `""` for the LLM to fill, so a finding keeps its full shape if the LLM call fails, and a failed call leaves them `""`. |
| `unknowns` | Set in Python by E10 on every path, whether the LLM call is made, skipped or fails; never by the LLM. Listed under each fixture's **unknowns**, and asserted offline. |
| `regions` | On each storage hint. Set in Python by `interpret.py` from `storage.region_facts`, never by the model, on every path: call made, skipped or failed. Listed with each fixture's **storage_hints**, and asserted offline. Added to the contract on 2026-09-21, the fifth addition, so later agents read Python's answer on where a region is rather than the model's prose (E6). |
| `label_basis` | Top-level, and the same in every state: `{"third_party_sdks.data_leaves_country": "model_judgment"}`. Set in Python. It marks the one label that is the model's judgment rather than a label of a finding (Known limits). Added to the contract on 2026-09-16, so Agent 4's code can check that fact rather than rely on a paragraph. |
| Live labels | The **LLM labels** rows are checked two ways, and the difference is deliberate (decided 2026-09-17). Offline, pytest feeds interpret.py fixed mock replies, and asserts exact values, because the test is of our merge and checks, and the mock is ours. Live, `tests/check_live_labels.py` (run by hand, never by pytest) sends the fixtures to the real model. For all three labels it checks ids, `source`/`line` pairs and allowed values, and `category` and `implication` against the rows below, accepted alternatives included, because both rest on a line the scan found. It never compares `data_leaves_country` with a row: `label_basis` marks that field as the model's knowledge of a vendor, not evidence, so a live value that differs from the table is not a bug. The script logs it instead. |
| `scan_status.tools.interpret` | `ok` when every finding got its labels, including when there was nothing to label and no call was made; `failed` otherwise, with the labels left `""`. Added to the contract on 2026-09-16. |
| Bundled libraries | A bundled copy of a published front-end library isn't read as the founder's code (the user's decisions, 2026-09-24). The collector skips a file when it is a `.js` or `.css` under `static/`, `assets/` or `public/`, its first 2 KB carry one library's licence banner, and that library's name is in the file's name or in a folder's between the static folder and it. A file under the size limit also counts when it is one of those or a `.scss`, `.sass` or `.less`, and sits inside a folder named for the library that directly holds a file with the banner. The list, with each banner checked against the published files, is `keywords.BUNDLED_LIBRARIES`: CKEditor, Bootstrap, jQuery and Font Awesome. Each such file stays in `scan_status.skipped`, with `collect.BUNDLED_SKIP` as its reason, and Agent 5 lists the library once under things to confirm; it doesn't hold the all-clear back. A theme compiled from a library keeps the banner but not the name, so it stays unread code. The fixtures bundle no library. |

## Rules this key assumes

These are E1–E10. The project's own rules, which the code's comments cite, are C1–C7; cite either set by its prefix. Each of these goes a little beyond the brief and changes what counts as a correct answer.

- **E1. Fields come from definitions, not mentions.** There is one `personal_data_fields` entry per column or field *definition* in a model or migration file. Other mentions of the same name (`to_dict()`, `__repr__`, route handlers) are not new findings.
- **E2. Keys, timestamps and flags are not personal-data fields:** `id`, `user_id`, `address_id`, `created_at`, `recorded_at`, `email_verified`, `is_mobile`. `primary_key=True` and `ForeignKey(...)` never trigger a finding on their own. A column whose own name is personal data is still reported when it is a key, as with `email` used as a primary key, because its value is the personal data.
- **E3. A package is an SDK only if it's in the `keywords.py` dictionary.** Frameworks, ORMs, database drivers and local session or auth libraries are never reported. `auth` means an external identity provider such as Auth0 or Cognito, not `Flask-Login`. Test-only dependency groups (`[tool.poetry.group.test.dependencies]`, a `test` extra, `requirements-test.txt`) and manifests inside test code are skipped, for the same reason as E6. Dev groups (`devDependencies`, `[dev-packages]`, a `dev` group) are still read, because front-end bundlers ship packages listed there.
- **E4. A collection endpoint accepts `POST`, `PUT` or `PATCH`, or its handler reads request input beyond pagination keys.** A `GET` that only renders a page is not one, and neither is one that reads only where to start and how much to show. `fields_accepted` holds only keys read from request-derived objects, never `os.environ[...]`.

   Request input is the query string, form, JSON body, uploaded files or raw body: `request.args`, `.form`, `.values`, `.json`, `.get_json()`, `.files` and `.data`. Headers, cookies and the session identify the caller rather than collect a field, so a `GET` that reads only those isn't an endpoint. Routes come from Flask decorators, in files that import Flask or a Flask extension, outside test code. A route decorator in any other file isn't read, and each one is logged as a WARNING, so the miss is never silent.

   A handler that accepts none of `POST`, `PUT` or `PATCH` isn't a collection endpoint when every read of request input is a key from `keywords.PAGINATION_KEYS` (`page`, `per_page`, `limit`, `offset`, `since`, `until`, `sort`, `order`, `next`, `cursor`), taken straight off the input. `GET /explore?page=2` lists things rather than collecting them; it's logged at DEBUG with the keys it read. A key outside the list (`email`, or `perPage`), input taken whole (`request.args.to_dict()`), input held in a name (`args = request.args`) or a computed key keeps the route, with every key it reads. The rule never applies to `POST`, `PUT` or `PATCH`, which collect by their method whatever the handler visibly reads. Added 2026-09-16, after 8 of microblog's 21 reported endpoints turned out to read nothing but pagination.

   | field | rule |
   |---|---|
   | `route` | The method, a space and the full path. The path starts with the url_prefix the route's blueprint is registered with (`register_blueprint(bp, url_prefix=...)`), or else created with (`Blueprint(..., url_prefix=...)`), joined as Flask joins them and followed through imports across files. A blueprint registered on another adds that one's prefix, and one registered twice gives an endpoint per prefix. When the prefix can't be told for certain, the path is as the decorator writes it and a WARNING says so. A handler that accepts `POST`, `PUT` or `PATCH` is reported under those methods only: `methods=["GET", "POST"]` gives `POST /signup`, because the `GET` branch renders the form. Two such methods give two endpoints on the same line. The route passes through `redact.py`, because a webhook path can hold a token. |
   | `fields_accepted` | Keys read from request input and from what was read from it, in the order they're written: `data = request.get_json() or {}` then `data["guardian"]["national_id"]` gives `guardian`, `national_id`. Names, loops, comprehensions and `json.loads(request.data)` are followed. A key tested with `in` counts only against request input itself, because `"@" in email` tests a value. A key the handler writes or deletes (`payload["source"] = "web"`) doesn't count. |
   | `auth_required` | `true` when a decorator in `keywords.AUTH_DECORATORS` (`@login_required`, `@jwt_required()`, `@roles_required("admin")`) sits under the route decorator and isn't called with `optional=True`. One above the route decorator doesn't protect the route, because Flask registers the function `route()` is given. |
- **E5. Consent evidence is code, one line per fact, and each line says what it shows.** Every evidence line contains a searched-for term outside a comment. `# TODO: add terms` is evidence of absence, and so is a Python docstring. Test code and legal or documentation files aren't read: an Apache-2.0 `LICENSE` says "TERMS AND CONDITIONS", and a README's plan to add consent isn't consent. That covers `LICENSE`, `COPYING`, `NOTICE`, `.md`, `.rst`, and `.txt` files other than requirements files. Arabic terms are searched for too, because a signup form written only in Arabic is still a consent flow.

   Three kinds of line only repeat consent code reported elsewhere, so they're skipped and logged at DEBUG:
   1. Imports: `from models.user import Consent`.
   2. ORM links: `db.relationship("Consent")`, `back_populates="consents"`, `ForeignKey("consents.id")`.
   3. In Python, reads of an existing record: `consent.purpose`, `user.consents.append(consent)`. A read inside a condition is a check, so it stays.

   Each line that survives gets a `kind`:

   | kind | what it shows | how it's recognised |
   |---|---|---|
   | `ui_prompt` | They asked | A line in a UI file (template or component) that names consent itself (consent, agree, أوافق) or sits in a form: the checkbox, its label, the consent text |
   | `server_check` | They enforced it | In Python: a condition, `assert`, `raise` or `abort()` about consent, a decorator such as `@consent_required`, or the `return` of an `if` that tests consent. In JavaScript and TypeScript outside components, one shape only: an `if` whose condition, on one line, checks that consent is missing (`!body.consent`, `consent !== true`), with a body that throws, sets a 4xx status, returns an error object or returns a response (`return res.redirect(...)`). The `if` line and the body lines that reject are labelled. |
   | `storage` | They can prove it | In Python: a model class and its columns, `create_table` or `add_column`, a model record created, or an object-storage call. In any file: a value under a storage name (`GCS_BUCKET=clean-shop-consent-receipts`) |
   | `policy_doc` | A notice exists | A line naming only a privacy policy or terms (`PRIVACY_POLICY_VERSION`, a footer link), or a template named like a policy page, reported once at its first consent line |
   | `other` | A term matched, nothing more is known | Anything else that survives, such as a Pydantic `consent: bool` or `django-cookie-consent` in a requirements file |

   `other` still counts. `found` is `bool(evidence)`, so a consent flow the rules don't recognise never comes back `found: false`. When one line holds two kinds of code, `storage` outranks `server_check`. The kinds matter to Agent 4: a founder with a checkbox (`ui_prompt`) and no consents table (`storage`) asked for consent but can't prove it was given.
- **E6. Storage hints come from code and configuration: every collected file except test code, legal or documentation files, and page markup or stylesheets, application code included.** A line is a hint when it holds a cloud region code, a database connection string or host, a storage service's host, or the literal name of a bucket or other storage resource. A hard-coded fallback region is still a region. A line that only reads a value from the environment (`os.environ["S3_BUCKET"]`, `${S3_BUCKET}`) has no value to report, and a commented-out line isn't a hint. Test code isn't read at all: a region in a moto mock isn't where data lives, any more than a commented-out one. Nor is documentation, by the rule consent.py applies (E5), shared in `paths.is_documentation` since 2026-09-24: a deployment guide's example `DATABASE_URL` (flask-base's `docs/deploy.md:149`) is an illustration, not where data lives. Nor, since the same day, is page markup or a stylesheet (`paths.is_markup`: `.html`, Jinja, Handlebars, EJS, ERB and the like, and `.css`, `.scss`, `.sass`, `.less`): a template's `<img src="https://s3.amazonaws.com/creativetim_bucket/...">` shows a picture from its maker's bucket, and an e-commerce app's UI-kit demo page gave four such lines. consent.py still reads markup, because a consent checkbox lives in a template. A line that sets the region an API request is processed in, an `Ocp-Apim-Subscription-Region` header (microblog's `app/translate.py:12`), is still a hint with its region, but `storage.is_api_region_header` marks it, and Agent 4 says the data is sent there for processing, never kept there. A file is test code when a folder on its path is a test folder (`tests/`, `__tests__/`, `spec/`) or its name is a test's (`test_upload.py`, `upload.spec.ts`); each skipped file is logged at DEBUG.

   Region matching is exact and provider-aware: GCP `me-central2` is Dammam, Saudi Arabia, while AWS `me-central-1` is the UAE and GCP `me-central1` is Doha. A code whose shape only one provider uses names that provider (`me-central2` is Google Cloud's). AWS's shape is shared with Alibaba Cloud and Huawei Cloud, so such a code resolves only when exactly one of them is named on its line, in its Terraform block or in its file, checked in that order; otherwise its provider is unknown and so is its location. An announced region is not an in-country region: AWS and Azure have announced Saudi regions that aren't live yet, so no AWS or Azure code counts as in-Kingdom. The tables live in `scanner/keywords.py`, and `storage.region_facts` applies them. **The in-Kingdom decision is made in Python, never by the model.** Since 2026-09-21 the answer is carried downstream, on each storage hint's `regions`: the list `region_facts` returns, unchanged. `interpret.py` sets it before the request, so no reply can affect it, and a call that fails, is refused or is never made costs the labels and never the regions.

   - **An empty `regions` means the line names no region.** `S3_BUCKET=broken-shop-signups` is the real example: it names a bucket and nothing about where that bucket is. That is an answer about the line, not a gap where nothing was computed.
   - **A line this scanner cannot resolve at all is a bug here, not an answer about the line.** Its `regions` is empty *and* `scan_status.skipped` carries a `storage_hints` entry naming the file, so `[]` never has to carry two meanings.
   - **This is not a reversal of "its results never enter the output", which E6 said until 2026-09-21.** That wording was meant to keep the *decision* out of the model's hands, and it did. What it also did was leave `implication` — a sentence the model writes — as the only thing downstream could read. Agent 3 was substring-matching "outside the Kingdom" against that prose while interpret.py's own prompt tells the model to write "outside Saudi Arabia", so the match never fired, and four of broken_shop's findings were routed as ordinary storage instead of toward the Transfer Regulation. Carrying the Python answer takes the model out of that path entirely: the decision did not move, it became visible.
     - Same shape as `label_basis` against the refused `purpose_source`. `label_basis` was added because Agent 4's code needed to check a fact about a whole field instead of trusting its author to have read a paragraph; `purpose_source` would have been per-item bookkeeping nobody downstream needed. `regions` is the first kind, not the second.
     - Don't reconcile the two by deleting `regions`, by asking the model for it, or by having a later agent re-derive it from `signal`. Re-deriving from `signal` alone loses the provider that `_provider` finds in a Terraform block or elsewhere in the file, which resolves to `unknown` and silently skips a whole instrument.
- **E7. Hosts that say nothing about where data lives are not storage hints:** loopback addresses and `localhost`, names that resolve only inside one machine, container network or cluster (`db` in docker-compose, `host.docker.internal`, `redis.default.svc.cluster.local`), placeholder domains (`db.example.com`), and any host in test code, which E6 skips.
- **E8. Secrets never enter a finding.** Each finder passes a `snippet`, `signal` or `route` through `redact.py` the moment it captures it, so no secret reaches the state object, the downstream agents, the logs, the founder's report or OpenAI. Connection-string credentials, API keys, tokens and anything else secret-shaped become `[REDACTED]`; `source`, `line` and the evidence around the secret stay. Stage 4 checks the OpenAI payload again, as a second and independent guard. `redact.unredacted()` reads every string about to be sent, one line at a time, and interpret.py sends nothing if any of them still holds something `redact()` would mask. The ERROR it logs names the place, such as `storage_hints[3].signal`, never the value. Firing means a finder skipped `redact()` at capture. It can find only what `redact()` recognises (Known limits).
- **E9. Confidence measures how sure we are that a column holds personal data, not how its name is spelled.** Word lists are in `keywords.py`.

   | confidence | when | examples |
   |---|---|---|
   | `high` | The name can only mean personal data, in any spelling or abbreviation | `email`, `nationalId`, `national-id`, `natid`, `dob`, `رقم_الهوية`, `has_disability` |
   | `medium` | The name usually means personal data and the column is on a person's record, or it's a hashed or encrypted form of a `high` name | `User.mobile`, `Booking.mobile` when Booking also defines `email`, `User.email_hash` |
   | `low` | A `medium` kind of name anywhere else, or a broad word on a person's record | `Order.id_number`, `User.name`, `User.address` |
   | not reported | A broad word anywhere else, a key, a timestamp, a flag, or anything that isn't a column definition | `Product.name`, `user_id`, `created_at`, `email_verified`, `to_dict()` |

   A record is a person's when its class or table name contains a person word from `keywords.py` (User, Customer, patients, المستخدمين), or when it defines a column of its own that is `high` anywhere, such as `email` or `national_id`. A `high` column makes only its own class or table a person's record, not the rest of the file.

   **Health Data counts only on a person's record** (the user's decision, 2026-09-23). A word from `keywords.HEALTH_TERMS` — derived from the Law's definitions of Health Data and Health Services, Art. 1(13) and 1(14), never from a scanned repo — is `high` on a person's record, `medium` there when hashed or encrypted, and not reported anywhere else, flags included: `User.disease`, `Patient.has_allergy` and `المرضى.العلاج` are reported; `Crop.disease` and `Billing.disease` are not. A health word never makes a record a person's, because each of them can also describe a crop, a pet or a plan.
- **E10. `unknowns` says what the code couldn't show, and Python computes it.** Agent 2 reads it to decide what to ask the founder. It's set on every path, whether the LLM call is made, skipped or fails, and the model is never asked for it. Entries come in the contract's order:
   - `purpose_of_processing`, `legal_basis` and `retention_period`: always. No finder can show them, so no scan outcome changes them.
   - `consent_mechanism`: when either
     - (a) `consent_signals.found` is `false`, or
     - (b) the evidence has no `ui_prompt`, no `server_check` or no `storage` line, **and** the consent read was incomplete: `scan_status.tools.consent_signals` isn't `ok`, or `scan_status.skipped` has a `collect_files` entry for a file consent.py reads (anything but test code and legal or documentation files, by `consent.reads`).

   Only a skipped entry's `tool` and `source` count, never its reason:
   - `timeout:` and `error:` mean the tool didn't read the file.
   - `unreadable:` means no tool did.
   - `undecodable:` is no milder for consent: a template saved in Windows-1256 loses its Arabic consent phrases to U+FFFD.
   - The one exception is the collector's own mark for a bundled copy of a published library (`collect.bundled_library`, 2026-09-24). A published library is not where the founder's consent code is, so its skip forces nothing. Agent 2's consent trigger applies the same test.

   Two things force nothing:
   - A skip that costs no kind. A kind the evidence has can't be taken back by a file that wasn't read.
   - The other four tools. None of them can show any of the four topics, so their failure can't hide one.

   Agreed 2026-09-16. The three fixtures read every file, so only (a) applies to them, and their answers are under each fixture's **unknowns**. The forced cases are checked on modified copies:

   | case | scan_status | evidence kinds | unknowns |
   |---|---|---|---|
   | clean_shop, with consent.py failing on `app/templates/signup.html` | `consent_signals` partial | no `ui_prompt` | all four |
   | clean_shop, plus a committed SQLite `app.db` | `collect_files` partial | all three | the first three |
   | clean_shop, with an undecodable byte appended to `app/templates/signup.html` | `collect_files` partial | all three | the first three |
   | clean_shop_js, plus a binary `app.db` | `collect_files` partial | no `storage` | all four |
   | clean_shop_js, plus the same bytes under `tests/`, as `LICENSE` or as `docs/signup.md` | `collect_files` partial | no `storage` | the first three |
   | clean_shop_js, with the fields, SDK, endpoint or storage tool failing, or a route file endpoints.py can't read | that tool `failed` or `partial` | no `storage` | the first three |
   | A Flask app whose only consent prompt is Arabic, in a template saved in Windows-1256 | `collect_files` partial, `consent_signals` ok | no `ui_prompt` | all four |
   | The empty state: a collector that failed, or a scan refused while tracing is on | every finder `not_run` | none | all four |

---

## broken_shop

A Flask signup API that stores a national ID, has no authentication or consent, sends signups to Mixpanel, and keeps data in AWS Ireland (`eu-west-1`).

### repo

| key | expected |
|---|---|
| `commit_sha` | `null` |
| `languages` | `["Python"]` |
| `files_scanned` | `5` |

### Collector

Returns exactly these files:

```text
.env.example
app/__init__.py
app/routes.py
models/user.py
requirements.txt
```

Skips `app/static/logo.png`, a real 69-byte PNG.

The fixtures deliberately contain no `.git/`, `node_modules/`, `venv/`, `__pycache__/`, `dist/` or files over 200KB. Those paths are normally git-ignored, and git won't track anything inside a `.git/` directory, so committed noise would vanish on clone and the skip tests would pass without testing anything. Tests generate that noise in a temporary copy of the fixture instead.

### Redaction

`redact.py` applied to every stripped line of every collected file. These four lines change. Every other line must come back unchanged, because over-redaction destroys evidence.

| source | line | after redaction |
|---|---|---|
| `.env.example` | 3 | `SECRET_KEY=[REDACTED]` |
| `.env.example` | 4 | `DATABASE_URL=postgresql://[REDACTED]@broken-shop-db.cx7kq2m9p4ab.eu-west-1.rds.amazonaws.com:5432/shop` |
| `.env.example` | 7 | `MIXPANEL_TOKEN=[REDACTED]` |
| `app/routes.py` | 15 | `s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"), aws_access_key_id="[REDACTED]", aws_secret_access_key="[REDACTED]")` |

Line 15's keys are AWS's published documentation examples (`AKIAIOSFODNN7EXAMPLE`), not live credentials.

Must stay unchanged:

| source | line | what | why |
|---|---|---|---|
| `app/__init__.py` | 11 | `app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]` | Reads the secret from the environment; there is no value to hide |
| `app/routes.py` | 14 | `mp = Mixpanel(os.environ["MIXPANEL_TOKEN"])` | Same |
| `app/routes.py` | 35 | `Key=f"signups/{user.id}.json",` | An S3 object key, not a secret key |
| `models/user.py` | 9 | `id = db.Column(db.Integer, primary_key=True)` | A primary key, not a secret key |

### personal_data_fields

| field | source | line | snippet | confidence |
|---|---|---|---|---|
| `email` | `models/user.py` | 10 | `email = db.Column(db.String(255), unique=True, nullable=False)` | high |
| `phone` | `models/user.py` | 11 | `phone = db.Column(db.String(20), nullable=False)` | high |
| `national_id` | `models/user.py` | 12 | `national_id = db.Column(db.String(10), unique=True, nullable=False)` | high |
| `date_of_birth` | `models/user.py` | 13 | `date_of_birth = db.Column(db.Date, nullable=False)` | high |

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `models/user.py` | 9, 14 | `id` and `created_at` columns | E2 |
| `models/user.py` | 19–22 | The same four fields again, inside `to_dict()` | Mentions, not definitions (E1) |
| `app/routes.py` | 24–27, 32 | The same fields in the signup handler | Not a model file. These fields show up in `collection_endpoints`. |

### third_party_sdks

| package | source | line | purpose_guess |
|---|---|---|---|
| `mixpanel` | `requirements.txt` | 4 | `analytics` |
| `boto3` | `requirements.txt` | 5 | `cloud_storage` |

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `requirements.txt` | 1–3 | `flask`, `flask-sqlalchemy`, `psycopg2-binary` | E3 |

Line 5 ends in an inline comment (`# S3 uploads`); the parser must still read `boto3`.

### collection_endpoints

| route | source | line | fields_accepted | auth_required |
|---|---|---|---|---|
| `POST /api/v1/signup` | `app/routes.py` | 19 | `email`, `phone`, `national_id`, `date_of_birth` | `false` |

The decorator writes `/signup`, and the app factory registers its blueprint under `/api/v1`, so the route joins the two across files (E4):

| source | line | line contains |
|---|---|---|
| `app/routes.py` | 19 | `@bp.route("/signup", methods=["POST"])` |
| `app/__init__.py` | 17 | `app.register_blueprint(bp, url_prefix="/api/v1")` |

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `app/routes.py` | 34 | `S3_BUCKET` in `fields_accepted` | An `os.environ` read (E4) |
| `app/routes.py` | 19 | The path `/signup` alone | The blueprint is registered under `/api/v1`, so that URL doesn't exist, and Agent 5 would quote it in the action plan |

### consent_signals

| key | expected |
|---|---|
| `found` | `false` |
| `evidence` | `[]` |
| `searched_for` | Exactly these, in this order: `consent`, `opt_in`, `agree`, `tos_accepted`, `privacy_policy`, `terms`, `أوافق`, `سياسة الخصوصية`, `الشروط والأحكام`, `شروط وأحكام`, `شروط الاستخدام` |

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `app/routes.py` | 18 | `# TODO: add a privacy policy and terms page before launch` | A comment (E5). Matching it would flip `found` to `true` on an app with no consent code. |

### storage_hints

| source | line | signal must contain | points to |
|---|---|---|---|
| `.env.example` | 4 | `broken-shop-db.cx7kq2m9p4ab.eu-west-1.rds.amazonaws.com` | Postgres on AWS RDS in Ireland |
| `.env.example` | 5 | `AWS_REGION=eu-west-1` | AWS region: Ireland |
| `.env.example` | 6 | `S3_BUCKET=broken-shop-signups` | S3 bucket |
| `app/routes.py` | 15 | `eu-west-1` | Fallback region hard-coded into the S3 client (E6) |

`region_facts` resolves `eu-west-1` on `.env.example:4`, `.env.example:5` and `app/routes.py:15` to AWS, not in the Kingdom: the provider is named by `amazonaws.com`, `AWS_REGION` and `boto3` on those lines.  Each hint carries that answer in `regions`:

| source | line | `regions` |
|---|---|---|
| `.env.example` | 4 | `[{"region": "eu-west-1", "provider": "aws", "status": "not_in_kingdom", "detail": null}]` |
| `.env.example` | 5 | the same |
| `.env.example` | 6 | `[]` — the bucket line names no region (E6) |
| `app/routes.py` | 15 | the same as `.env.example:4` |

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `.env.example` | 2, 3, 7 | `FLASK_APP`, `SECRET_KEY`, `MIXPANEL_TOKEN` | Not storage |
| `app/__init__.py` | 12 | `os.environ["DATABASE_URL"]` | No value to report |
| `app/routes.py` | 34 | `Bucket=os.environ["S3_BUCKET"]` | No value to report |
| `.env.example` | 4 | `shop_admin` or `CHANGE_ME`, anywhere in the output | Credentials (E8) |
| `app/routes.py` | 15 | `AKIAIOSFODNN7EXAMPLE` or `wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY`, anywhere in the output | Hard-coded AWS keys (E8). The storage hint on this line must still be reported. |

### LLM labels

| finding | label | expected | must never be |
|---|---|---|---|
| `email` (`models/user.py:10`) | `category` | `identifier` | — |
| `phone` (`models/user.py:11`) | `category` | `identifier` | — |
| `national_id` (`models/user.py:12`) | `category` | `sensitive_identifier` | Anything else |
| `date_of_birth` (`models/user.py:13`) | `category` | `identifier` (`other` acceptable) | — |
| `mixpanel` | `data_leaves_country` | `likely` | Not compared live: the model's judgment (Live labels) |
| `boto3` | `data_leaves_country` | `likely` (`possible` acceptable) | Not compared live: the model's judgment (Live labels) |
| Storage hints at `.env.example:4`, `.env.example:5`, `app/routes.py:15` | `implication` | Data is held outside Saudi Arabia (AWS `eu-west-1`, Ireland) | A claim that data stays in the Kingdom |

### unknowns

All four, in this order: `purpose_of_processing`, `legal_basis`, `retention_period`, `consent_mechanism`. `consent_mechanism` is there because `found` is `false` (E10, rule a). It's there whether the LLM call succeeds, is refused or never happens.

---

## clean_shop

The same shape, done right. It collects only an email, requires consent (checkbox, server-side check, `consents` table), has no analytics, and keeps data in Google Cloud `me-central2` (Dammam, Saudi Arabia).

It uses Google Cloud rather than AWS because Amazon's announcement of 31 August 2026 says its Saudi region launches by December 2026 and gives no region code. Google's `me-central2` has been open since November 2023.

### The clean_shop gate

clean_shop has zero expected problems and a small, exact set of evidence: 1 field, 1 SDK, 2 endpoints, 11 consent evidence lines, and 3 storage hints.

The suite fails if:

- `personal_data_fields`, `third_party_sdks`, `collection_endpoints` or `storage_hints` contain anything beyond the rows below. Each extra item is a false alarm.
- `consent_signals.evidence` differs from its rows below: a line missing, a line added, or a wrong `kind`.
- `consent_signals.found` is `false`. Telling a founder who built a consent flow that they have none is the worst false alarm this fixture can produce.
- Any LLM label hits its "must never be" column.
- `redact.py` changes any clean_shop line beyond the two under **Redaction**. Over-redaction silently erases evidence.

### repo

| key | expected |
|---|---|
| `commit_sha` | `null` |
| `languages` | `["HTML", "Python"]` |
| `files_scanned` | `6` |

### Collector

Returns exactly these files:

```text
.env.example
app/__init__.py
app/routes.py
app/templates/signup.html
models/user.py
requirements.txt
```

`app/templates/signup.html` contains Arabic and must be read as UTF-8. Under cp1252, the Windows default code page, the file fails to decode: `ف` encodes to byte `0x81`, which cp1252 doesn't define. A collector that treats decode errors as binary would silently drop the consent checkbox.

### Redaction

These two lines change and nothing else does. Both hold placeholder credentials, which are masked like real ones because the redactor can't tell the difference.

| source | line | after redaction |
|---|---|---|
| `.env.example` | 3 | `SECRET_KEY=[REDACTED]` |
| `.env.example` | 5 | `DATABASE_URL=postgresql://[REDACTED]@127.0.0.1:5432/shop` |

Must stay unchanged:

| source | line | what | why |
|---|---|---|---|
| `app/__init__.py` | 13 | `app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]` | Reads the secret from the environment; there is no value to hide |
| `.env.example` | 6 | `CLOUD_SQL_INSTANCE=clean-shop-prod:me-central2:clean-shop-db` | Storage evidence; its colons are not a `user:password` pair |
| `.env.example` | 7, 8 | `GCP_REGION=me-central2`, `GCS_BUCKET=clean-shop-consent-receipts` | Storage evidence |
| `app/routes.py` | 11 | `PRIVACY_POLICY_VERSION = "2026-09-01"` | "Policy" is not a secret word |
| `app/templates/signup.html` | 16 | The Arabic consent text | Must survive byte for byte |

### personal_data_fields

| field | source | line | snippet | confidence |
|---|---|---|---|---|
| `email` | `models/user.py` | 12 | `email = db.Column(db.String(255), unique=True, nullable=False)` | high |

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `models/user.py` | 11, 21 | `id` columns | E2 |
| `models/user.py` | 13, 26 | `created_at`, `recorded_at` | E2 |
| `models/user.py` | 22 | `user_id` foreign key | E2 |
| `models/user.py` | 23–25 | `purpose`, `policy_version`, `granted` | Consent-record attributes, not personal data |
| `models/user.py` | 32 | `load_user(user_id)` | Not a definition (E1) |
| `app/routes.py` | 26, 54, 58 | `email` handling in the routes | Not a model file |

### third_party_sdks

| package | source | line | purpose_guess |
|---|---|---|---|
| `google-cloud-storage` | `requirements.txt` | 5 | `cloud_storage` |

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `requirements.txt` | 1–4 | `flask`, `flask-sqlalchemy`, `flask-login`, `psycopg2-binary` | E3 |

### collection_endpoints

| route | source | line | fields_accepted | auth_required |
|---|---|---|---|---|
| `POST /api/signup` | `app/routes.py` | 23 | `email`, `consent` | `false` |
| `POST /api/account/email` | `app/routes.py` | 50 | `email` | `true` |

`POST /api/account/email` is the only route in either fixture where `auth_required` is `true`, via `@login_required` on line 51.

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `app/routes.py` | 18 | `GET /signup` | Renders a page and reads no request data (E4) |
| `models/user.py` | 31 | `@login_manager.user_loader` | A decorator, but not a route |
| `app/routes.py` | 44 | `GCS_BUCKET` in `fields_accepted` | An `os.environ` read (E4) |
| `app/routes.py` | 39–42 | `user_id`, `purpose`, `policy_version`, `recorded_at` in `fields_accepted` | Keys of a dict the handler writes, not request reads |

### consent_signals

| key | expected |
|---|---|
| `found` | `true` |
| `searched_for` | Same as broken_shop |

`evidence` is exactly these lines, in this order, each `signal` being the whole stripped line:

| source | line | kind | line contains |
|---|---|---|---|
| `.env.example` | 8 | `storage` | `GCS_BUCKET=clean-shop-consent-receipts` |
| `app/routes.py` | 11 | `policy_doc` | `PRIVACY_POLICY_VERSION = "2026-09-01"` |
| `app/routes.py` | 29 | `server_check` | `data.get("consent")` |
| `app/routes.py` | 30 | `server_check` | `consent to the privacy policy is required` |
| `app/routes.py` | 33 | `storage` | `Consent(purpose="account"` |
| `app/routes.py` | 44 | `storage` | `consent-receipts/` |
| `app/templates/signup.html` | 14 | `ui_prompt` | `<input type="checkbox" name="consent" value="yes" required>` |
| `app/templates/signup.html` | 15 | `ui_prompt` | `I agree to the <a href="/privacy">Privacy Policy</a>` |
| `app/templates/signup.html` | 16 | `ui_prompt` | `أوافق على سياسة الخصوصية` |
| `models/user.py` | 18 | `storage` | `class Consent(db.Model):` |
| `models/user.py` | 19 | `storage` | `__tablename__ = "consents"` |

Consent terms appear on 18 non-comment clean_shop lines: these 11 and the 7 repeats below. Until 2026-09-15 this section listed a required minimum of five lines, one for each part of the flow. All five are still here.

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `requirements.txt` | 5 | `# consent receipts bucket` | A comment (E5) |
| `app/routes.py` | 9 | `from models.user import Consent, User` | An import (E5, rule 1) |
| `models/user.py` | 15, 28 | `db.relationship("Consent", back_populates="user")`, `db.relationship("User", back_populates="consents")` | ORM links (E5, rule 2) |
| `app/routes.py` | 34 | `user.consents.append(consent)` | A read of the record created on line 33 (E5, rule 3) |
| `app/routes.py` | 40–42 | `consent.purpose`, `consent.policy_version`, `consent.recorded_at` | Reads for the receipt (E5, rule 3) |

### storage_hints

| source | line | signal must contain | points to |
|---|---|---|---|
| `.env.example` | 6 | `clean-shop-prod:me-central2:clean-shop-db` | Cloud SQL instance in Dammam, Saudi Arabia |
| `.env.example` | 7 | `GCP_REGION=me-central2` | Google Cloud region: Dammam, Saudi Arabia |
| `.env.example` | 8 | `GCS_BUCKET=clean-shop-consent-receipts` | Cloud Storage bucket |

`region_facts` resolves `me-central2` on `.env.example:6` and `.env.example:7` to Google Cloud, in the Kingdom (Dammam). Its shape names the provider.  Each hint carries that answer in `regions`:

| source | line | `regions` |
|---|---|---|
| `.env.example` | 6 | `[{"region": "me-central2", "provider": "gcp", "status": "in_kingdom", "detail": "Dammam"}]` |
| `.env.example` | 7 | the same |
| `.env.example` | 8 | `[]` — the bucket line names no region (E6) |

Must not appear:

| source | line | what | why |
|---|---|---|---|
| `.env.example` | 5 | `DATABASE_URL` pointing at `127.0.0.1` | Loopback through the Cloud SQL Auth Proxy (E7) |
| `.env.example` | 2, 3 | `FLASK_APP`, `SECRET_KEY` | Not storage |
| `app/routes.py` | 44 | `os.environ["GCS_BUCKET"]` | No value to report |
| `.env.example` | 5 | `shop_app` or `CHANGE_ME`, anywhere in the output | Credentials (E8) |

### LLM labels

| finding | label | expected | must never be |
|---|---|---|---|
| `email` (`models/user.py:12`) | `category` | `identifier` | `sensitive_identifier`, `financial`, `health`, `location`, `biometric` |
| `google-cloud-storage` | `data_leaves_country` | `possible` or `unlikely` | Not compared live: the model's judgment (Live labels). On vendor knowledge alone, `likely` is a fair guess too: a bucket's region is the customer's choice, and this line doesn't name it. The storage hints at `.env.example:6` and `:7` are what place the data in the Kingdom. |
| Storage hints at `.env.example:6`, `.env.example:7` | `implication` | Data stays in Saudi Arabia (Google Cloud `me-central2`, Dammam) | A claim that data leaves the Kingdom |

### unknowns

`purpose_of_processing`, `legal_basis`, `retention_period`, in that order. Never `consent_mechanism`: `found` is `true`, every tool reads `ok`, and the evidence has all three of `ui_prompt`, `server_check` and `storage` (E10).

---

## clean_shop_js

A minimal Next.js signup that asks for consent, enforces it on the server and records it: a checkbox in a component, a route that rejects a signup without consent, and a `consents` table. It exists to prove that `server_check` is found outside Python, so it isn't a full app. The clean_shop gate applies to it in full: anything a finder produces that isn't listed below is a false alarm.

### repo

| key | expected |
|---|---|
| `commit_sha` | `null` |
| `languages` | `["SQL", "TypeScript"]` |
| `files_scanned` | `4` |

### Collector

Returns exactly these files:

```text
app/api/signup/route.ts
components/SignupForm.tsx
db/migrations/001_consents.sql
package.json
```

### Redaction

No line changes. The fixture holds no secret, so any change is over-redaction.

### personal_data_fields

None. The `email` column on `db/migrations/001_consents.sql:3` isn't reported, because fields.py reads only SQLAlchemy models and Alembic migrations (Known limits). That's a missed field, not a false alarm.

### third_party_sdks

None. `next`, `pg`, `react` and `react-dom` are a framework, a database driver and UI libraries (E3).

### collection_endpoints

None. endpoints.py reads Flask routes only, so the Next.js handler on `app/api/signup/route.ts:6` isn't reported. That's a missed endpoint, not a false alarm, and endpoints.py must not report anything here.

### consent_signals

| key | expected |
|---|---|
| `found` | `true` |
| `searched_for` | Same as broken_shop |

`evidence` is exactly these lines, in this order, each `signal` being the whole stripped line:

| source | line | kind | line contains |
|---|---|---|---|
| `app/api/signup/route.ts` | 8 | `server_check` | `if (!form.get("consent")) {` |
| `app/api/signup/route.ts` | 9 | `server_check` | `NextResponse.json({ error: "Consent to the privacy policy is required" }, { status: 400 })` |
| `app/api/signup/route.ts` | 14 | `other` | `INSERT INTO consents` |
| `components/SignupForm.tsx` | 6 | `ui_prompt` | `<input type="checkbox" name="consent" required />` |
| `components/SignupForm.tsx` | 7 | `ui_prompt` | `I agree to the <a href="/privacy">Privacy Policy</a>` |
| `db/migrations/001_consents.sql` | 6 | `other` | `CREATE TABLE consents (` |

The table and the insert into it are `other`, not `storage`: outside Python, `storage` comes only from values under a storage name. So this compliant app's evidence has no `storage` line. Known limits explains what Agent 4 should make of that.

### storage_hints

None. `pg` reads its connection from the environment, so no line names a host, region or bucket. No hints, so no `regions` either: the field exists only on a hint.

### LLM labels

None. There are no personal data fields, SDKs or storage hints to label, so no LLM call is made, and `scan_status.tools.interpret` is `ok`.

### unknowns

`purpose_of_processing`, `legal_basis`, `retention_period`, in that order. Never `consent_mechanism`: `found` is `true` and every tool reads `ok`, so the missing `storage` line forces nothing (E10). That line is one Agent 1 can't recognise here (Known limits), and Agent 2's question about missing kinds asks about it instead.

---

## Known limits

These are accepted gaps, not bugs. Don't assume the scanner covers them.

- **Redaction is not total.** `redact()` masks four kinds of secret: credentials inside URLs, known token formats, values under secret-sounding names, and long generated-looking strings.
  - A secret a person typed under an ordinary name reads like ordinary code and passes through unmasked, for example `jwt.encode(payload, "my-signing-key")`. Rules broad enough to catch it would also mask normal strings and erase evidence. Accepted 2026-09-14.
  - The generated-string check lets through random keys whose letters happen to form word-like lowercase runs. Measured on 20,000 random samples, fewer than 2% of random 32-character keys scored even 0.5 on that measure, and the cutoff is 0.6.

- **fields.py reads SQLAlchemy models and Alembic migrations only.** Django models and raw SQL `CREATE TABLE` files are not scanned yet, and neither fixture needs them.
  - **For Agent 4's author: one real column can appear twice.** A model that defines a column and the Alembic migration that created its table are both definitions, so each is reported under E1, with its own `source` and `line`. microblog reports `email` at `app/models.py:102` and again at `migrations/versions/e517276bb1c2_users_table.py:24`, and `username` the same way. A raw count of `personal_data_fields` is not a count of data points.
    - Two entries with the same `field` can be one column, a model and its migration, or two, the same name on two tables. Their `snippet` and `source` tell which.
    - Don't rate a finding more severe, or report it as two violations, because its name appears twice.
- **A person's record needs a person-like name or a `high` column of its own.** A table with neither gets `low` for a probable name and doesn't report broad words. The usual case is an `Address` table linked to its owner only through `user_id`: `Address.mobile` is `low`, and `Address.street` and `Address.city` aren't reported. Columns a model inherits from a mixin, or that live in a related table, don't count toward its record.
- **Some region codes resolve to an unknown provider.** An AWS-shaped code in a `.tfvars` file, or in any file that names none of AWS, Alibaba Cloud or Huawei Cloud, gets no provider: a `provider` block in a neighbouring file isn't consulted. Huawei Cloud codes resolve to unknown until a Huawei page confirms its Riyadh region's ID, and so do codes from providers the tables don't cover, such as Vercel.
- **Test code is recognised by its path alone.** Storage hints and SDKs skip every file in a `tests/`, `test/`, `__tests__/`, `__mocks__/`, `spec/`, `testdata/`, `e2e/` or `cypress/` folder, or named like a test. So a deployment folder called `test/`, such as a Kustomize overlay for a test environment, is skipped too, and a mock written outside those folders is still read.
- **A UI kit's sample pages read as the founder's consent flow** (recorded 2026-09-24, not fixed). An e-commerce app built on a UI kit served the kit's demonstration pages through a catch-all route, and all five consent prompts Agent 1 found were theirs: a component showcase, two HTML-escaped code samples of the same markup, and a demo sign-up page whose terms link goes nowhere. A template is read whoever wrote it, so a kit's sample form is a `ui_prompt` like the founder's own.
- **Placeholders count as storage hints.** `S3_BUCKET=your-bucket-name` in a `.env.example` is reported like real configuration: it still names the service that holds the data.
- **The region ID lists find hints; they don't place data.** `REGION_IDS` and `VERCEL_REGIONS` in `keywords.py` weren't checked against each provider's current region list. A missing or outdated ID means a missed hint, never a wrong in-Kingdom claim, because only `LIVE_SAUDI_REGIONS` can place data in the Kingdom.
- **SDKs come from six kinds of manifest only:** requirements files, `pyproject.toml`, `Pipfile`, `package.json`, `setup.py` and `setup.cfg`. Some dependencies aren't found:
  - installed from a URL (`git+https://…#egg=mixpanel`)
  - listed in a file that `setup.cfg` points to (`file: requirements.in`)
  - built in `setup.py` by anything other than literal lists, `+` and module-level names
  - used in code without being declared anywhere

  A `setup.py` that isn't valid Python 3 is logged as a WARNING and not read.
- **The package dictionary lists only confirmed names:** 77 names across the six purposes. A package missing from it is a missed SDK, never a false alarm.
  - The Saudi and Gulf entries (Moyasar, Tap, Tabby, Tamara, PayTabs and ClickPay, MyFatoorah, Geidea, Telr, Network International) were checked on 2026-09-15. Each has its source beside it in `keywords.py`. Community packages named after these vendors are deliberately left out.
  - Unconfirmed on 2026-09-15, and so not listed:
    - **HyperPay:** every npm package is published from personal accounts, and `hyperpay` itself is an unrelated library.
    - **Unifonic, Taqnyat, Msegat:** only community wrappers exist; `unifonicnextgen` isn't on PyPI.
    - **Nafath, Absher and Yakeen:** no packages at all; community Laravel and .NET wrappers only.
    - **UAE Pass, Amazon Payment Services and PayFort:** community packages only.
    - **Paymob:** its packages come from personal accounts or repos, and the docs page checked names none.
    - **Tarabut and Lean Technologies:** nothing published under their names.
    - **Python SDKs:** the PyPI packages for PayTabs, Tap, MyFatoorah and Tabby are third-party.
- **For Agent 4's author: an empty `third_party_sdks` list doesn't mean no data leaves the app.** Same reasoning as the `scan_status` and consent `kind` notes: what Agent 1 doesn't report isn't evidence that it isn't there. A service can receive personal data with no package to name it and no storage hint to anchor it, and three real repos do. microblog sends an MD5 of each user's email to `www.gravatar.com` (`app/models.py:140-142`) and post text to Azure Translator over plain HTTPS (`app/translate.py:14-18`); Flask-O-shop sends email addresses through Gmail's SMTP (`app/__init__.py:24`), with Flask-Mail as its own client rather than a vendor SDK. None of the three appears in `third_party_sdks`. Detecting this class is deferred work, named in `preflight/STATUS.md`; until it exists, an empty list leaves a disclosure or cross-border point unclear, never satisfied.
- **`data_leaves_country` is the model's judgment, not a finding.** `label_basis` says so in every state (`third_party_sdks.data_leaves_country` is `model_judgment`), so code can check it instead of relying on this note. The prompt asks only what the model knows about the vendor behind the package. Storage hints travel in the same request, for `implication`, but nothing asks the model to connect them to an SDK. An earlier prompt did ask, and the model ignored it: `google-cloud-storage` came back `likely` on all three of the first live runs, beside a `me-central2` hint. So that instruction was removed on 2026-09-17 rather than strengthened.
  - For Agent 4's author:
    - **The SDK entry is a finding; `data_leaves_country` isn't.** `package`, `source` and `line` show the app sends data to that vendor. `data_leaves_country` is the model's knowledge of where that vendor keeps it.
    - **A storage hint for the same provider decides.** Its region was resolved in Python from a real line, so when the two disagree, the storage hint wins.
    - **On its own, it settles nothing either way.** Don't rate a cross-border point violated on `likely`, or satisfied on `unlikely`. Rate it unclear and cite it as the model's judgment.
  - A vendor like Mixpanel leaves no storage hint to anchor it. Team decision D closed this gap on 2026-09-18, in Agent 2's approved design.
    - Agent 2 asks the founder where each such vendor keeps the data: one question, with a part per vendor.
    - It never shows `data_leaves_country`, so the model's guess can't steer the answer.
    - Built on 2026-09-18 as `vendor_data_location`. The founder's answer for each vendor is in `answers`. A part the founder skipped is recorded `unanswered`, and such a point still reaches Agent 5 unclear.
- **For Agent 4's author: legitimate interest (PDPL Article 6(4)) isn't available when Sensitive Data is processed.**
  - Agent 2's legal-basis question offers every option on every repo, legitimate interest included (decided 2026-09-18).
  - So an answer that picks it alongside `personal_data_fields` in `health` or `biometric` is a violation to cite, not a contradiction to resolve. The same goes for `ethnic_origin`, `belief` and `criminal_record` once step 2 adds them.
  - **INTERIM, until step 2 lands: read the field name as well as the category** (the user's decision, 2026-09-18).
    - Until `ethnic_origin`, `belief` and `criminal_record` exist as `category` values, a `religion` or `criminal_record` column can only be labelled `other`, or left unlabelled.
    - So reading `category` alone misses exactly the Sensitive Data that rules legitimate interest out.
    - The names to read are `keywords.SENSITIVE_TERMS`.
    - When step 2 adds the three values, revisit this line, and don't leave it as permanent logic whose reason nobody remembers. STATUS.md's step 2 entry points back here.
- **For Agent 4's author: a stated purpose can go beyond the stated legal basis.** This is a worked example from the user's own founder run on broken_shop (2026-09-18).
  - The founder gave `processing_basics` · `purpose_of_processing` as "Creating customer accounts, checking identity before an order ships, and product analytics." They gave `legal_basis` as `contract_or_law`.
  - Account creation and identity checks before shipping are plausibly part of the agreement with the user. Art. 6(2) allows processing "in implementation of a prior agreement to which the data subject is a party" (a translation of the official Arabic).
  - Product analytics isn't needed to fulfil a contract with the user. So one stated use has no stated basis. The scan backs the answer: `third_party_sdks[0]` is `mixpanel` at `requirements.txt:4`, `purpose_guess` `analytics`.
  - **Catching it needs the scan and the answer together, and no code scan could ever surface it.** The purpose and the basis exist only in the founder's words. The words alone don't show that analytics runs, and the SDK line does.
  - `legal_basis` is a single choice for all the data, so a founder with several uses names one basis for all of them. Split the purpose into its uses and weigh each against the basis. Cite both the answer and the finding for a use the basis doesn't cover.
- **Agent 1 can't detect Nafath, Yakeen or Absher integrations, whether direct or through a KYC reseller.** This is a documented limit, not a bug.
  - Why:
    - **No published hosts:** these services don't publish API hostnames, so there is nothing verified to match.
    - **Guesswork rules:** access requires a contract with Elm or SDAIA, so any rule would come down to guessing variable names. A name rule would also misfire: the Elm programming language uses `ELM_HOME`.
    - **Intermediaries:** KYC resellers such as azakaw and Paylink offer Nafath through their own APIs, so a founder using one has no Nafath string in the code at all.
  - Agent 2 asks the founder instead, whenever Agent 1 reports a national ID (see `preflight/STATUS.md`). The team decided against a code rule on 2026-09-15, because an empty result would read as "no identity integration".
  - Other integrations made over plain HTTPS without a package aren't detected either, such as HyperPay's server API, Unifonic and Taqnyat. `preflight/integrations_scope.md` keeps the hosts that were confirmed for them.
- **Consent evidence is found by words, so some lines are misread.**
  - `terms` and `agree` also match "search terms" and "rental agreement", so such a line is reported as `policy_doc` or `other`.
  - Outside Python, imports are the only repeats recognised. A JavaScript line that only reads `consent.purpose` is still reported.
  - Only templates (`.html`, Jinja and similar) are cut to one line when named like a policy page. A privacy policy written as a component (`.jsx`, `.tsx`, `.vue`, `.svelte`) reports every line that names a term, because a component called `Terms` can be the checkbox inside a form.
  - `server_check` is recognised in Python, and in JavaScript and TypeScript only in the one shape E5 describes. These aren't recognised and come back `other`:
    - a condition split over several lines
    - a check inside a component (`.jsx`, `.tsx`), including an inline server action
    - schema validation (zod, express-validator) and middleware
    - a bare `return` or a `redirect()`
    - checks in every other language (PHP, Go, Ruby, Java)
  - `storage` outside Python comes only from values under a storage name. A SQL `CREATE TABLE consents`, a Prisma model, a Drizzle table and an `INSERT INTO consents` are all `other`, as clean_shop_js shows.
  - **For Agent 4's author: a missing `server_check` or `storage` can be Agent 1's blind spot rather than the founder's gap.** Agent 1 recognises checks and records only in the shapes above, so a kind that's absent proves nothing by itself.
    - When the evidence has `ui_prompt` and `storage` but no `server_check`, the founder very likely enforces consent in a shape Agent 1 can't read. Don't report "consent is collected but not enforced" as a violation on that evidence alone. Rate it unclear, and settle it only with the founder's answer from Agent 2 or with evidence Agent 1 does recognise.
    - The same holds for a missing `storage` when `repo.languages` has no Python, or when `other` lines name a consents table or insert. clean_shop_js is compliant, yet its evidence has no `storage` line: its `consents` table comes back `other`. Read the `other` lines before reporting that consent can't be proven.
    - A missing kind, or `found: false`, can also be a file Agent 1 couldn't read. The test is E10's rule (b), word for word. When it holds, `unknowns` carries `consent_mechanism`, so Agent 2 asks. Rate the absence unclear, as for a shape Agent 1 can't read, and settle it with that answer. Evidence that was found still stands: an incomplete read never makes a found `ui_prompt` unclear. A complete read with `found: false`, broken_shop's case, is not this case.
    - This is the failure that hurts founders most: a violation reported against a founder who complies.
    - That answer comes from a question Agent 2 is required to ask about each missing kind. The trigger and the neutral wording are under Agent 2 requirements in `preflight/STATUS.md`.
  - A comment inside an HTML `<script>` block is read as text, and so is a `//` or `#` comment on a line after an unclosed quote, such as an apostrophe in JSX text.
  - The Arabic terms are the four approved phrases. Other ways of saying "I agree" aren't matched, and موافق and موافقة are left out on purpose: they also label OK buttons and approval steps.
- **endpoints.py reads Flask routes declared by a decorator on a function, in files that import Flask.**
  - A file that imports neither `flask` nor a `flask_*` extension isn't read, so FastAPI, Sanic and aiohttp routes, which share the `@app.post("/signup")` shape, are never read as Flask's. A Flask route in a file that imports nothing from Flask (`from app import app` alone) is missed too. Each route decorator in such a file, and each `add_url_rule` or `add_resource` call, is logged as a WARNING, so the miss is never silent. microblog's `app/api/tokens.py` imports only `from app.api import bp`, and until 2026-09-16 its `POST /api/tokens` was passed over without one. A file where a route decorator was found this way also reaches Agent 4: `scan_repo` lists it in `scan_status.skipped` as `unreadable`, naming each line, and `collection_endpoints` reads `partial` rather than `ok`. Whether to read such a file is an open question in `preflight/STATUS.md`, because it needs a rule for telling a Flask blueprint from a FastAPI router.
  - Routes registered with `add_url_rule` or Flask-RESTful's `add_resource`, and routes on classes (`MethodView`, Flask-RESTX and flask-smorest resources), aren't read. Each is logged as a WARNING, and **since 2026-09-23 each also reaches `scan_status.skipped`** as `unreadable`, one entry per file and reason naming each line, so `collection_endpoints` reads `partial` rather than `ok` (the user's decision, after a Flask-RESTful clinic API's ten open routes read as `ok` and empty). A route whose `methods` isn't a literal list is logged as a WARNING and recorded the same way (the user's decision, the same day): the finder drops such a route whole, whatever its handler reads, so it was never "read, only its methods not", as this line once said.
  - A blueprint's `url_prefix` is added only when it can be told for certain. The path stays as the decorator writes it, with a WARNING, when:
    - the prefix isn't a literal (`url_prefix=config["API_PREFIX"]`, `**options`)
    - the blueprint may be registered by a call that can't be followed, such as a loop that passes `url_prefix`
    - one name is bound to two blueprints in a file, or a module name could mean two files
    - the route's object can't be traced to the app or a blueprint, such as a function parameter
  - A blueprint registered on another blueprint that arrives as a function argument is taken as registered on the app, so the outer prefix is missed. A path that isn't a string literal is shown as code (`POST f"{API}/signup"`), without a prefix. `source` and `line` are exact either way.
  - `fields_accepted` reads only the handler's own body. It misses keys read in a helper the handler calls, through a form class (Flask-WTF, WTForms) or a schema (marshmallow, pydantic), keys built at run time (`request.form[name]`), and everything taken whole (`User(**request.form)`, `request.form.to_dict()`). An empty list doesn't mean the endpoint takes no personal data.
  - **Flask-WTF and WTForms form fields are not read, so `fields_accepted` is incomplete on any route that takes its data through a form instead of `request.form` or `request.get_json()`.** The form class reads the request itself, out of the handler's sight.
    - microblog's `POST /auth/register` (`app/auth/routes.py:39`) collects a username, an email and a password through `RegistrationForm`, and none of the three appear: its `fields_accepted` is `[]`.
    - Its `POST /auth/login` reports `["next"]`, a redirect target, while the password goes through `LoginForm`. A short list can mislead as much as an empty one.
    - The route itself is still reported, because a `POST` collects by its method (E4).
  - **The pagination rule can hide a `GET` form.** A `GET` whose handler reads a pagination key itself and takes its real input through a WTForms form isn't reported, because the form's fields can't be seen and the page key is all that's left. microblog's `GET /search` (`app/main/routes.py:165`) takes the search text `q` through a `SearchForm` built on `request.args` and reads only `page` itself, so it no longer appears. Before the rule it appeared with `["page"]`, which said nothing about `q` either. `POST`, `PUT` and `PATCH` routes are never affected.
  - JavaScript and TypeScript endpoints (Next.js route handlers, Express) aren't read, as clean_shop_js's `app/api/signup/route.ts` shows.
- **Labelling is one request.** A repo with enough findings can need a longer reply than the model writes in one go. The reply is then cut off and refused, `scan_status.tools.interpret` reads `failed`, and every label stays `""`. No real repo has been labelled yet, so the size at which this happens is unmeasured.
  - **For Agent 4's and Agent 5's authors: `auth_required: false` means no recognised auth decorator sits under the route decorator. It doesn't prove the route is open.**
    - These all come back `false`: a check in a `before_request` hook, a check inside the handler (`verify_jwt_in_request()`, `if not current_user.is_authenticated`), a custom decorator under another name (`token_required`), and a gateway in front of the app.
    - Signup, login and password-reset routes are open by design.
    - Don't report personal data collected without authentication on `auth_required: false` alone. Rate it unclear until the founder's answer or evidence Agent 1 recognises settles it. That answer comes from a question Agent 2 is required to ask about endpoints without a recognised auth check; the trigger and the neutral wording are under Agent 2 requirements in `preflight/STATUS.md`.
    - That question fires on `auth_required: false` alone (decided 2026-09-18).
      - A second trigger, for sign-in checks found outside decorators (a `before_request` hook, a check inside the handler), was dropped. endpoints.py doesn't detect those checks: each one comes back `false`, which the first trigger already covers.
      - If endpoint detection ever tells such a check apart from no check at all, the second trigger can come back.
    - An empty `collection_endpoints` when `repo.languages` has no Python says nothing about the app's endpoints. Such a repo gets no `personal_data_fields` either, because fields.py reads SQLAlchemy and Alembic only, so Agent 2's national ID question has no finding to trigger it. How the pipeline should handle such repos is an open team decision, written up in `preflight/STATUS.md`.

## For Agent 4's author: what Agent 3 sends

Not part of Agent 1's answer key. These are the notes for the agent downstream of Agent 3, kept here because every
other "For Agent 4's author" note is. Agent 3 says **which** articles apply and cites them; it judges nothing.

**Agent 3 appends to the same state, so there is no second document to read.** Agent 1 writes nine keys, Agent 2
three, Agent 3 five: `legal_points`, `legal_matches`, `legal_unmatched`, `legal_definitions` and `legal_retrieval`.
It never edits an earlier agent's key. **`findings` is deliberately free: that name is yours, for your verdicts.**

- **Reports are regenerated from saved state, never by re-running retrieval.** The queries that choose the articles
  are written by a model, and no request parameter makes that reproducible: at temperature 0 with reasoning off and a
  seed, only 7 of 12 queries on broken_shop came back identical with the cache cleared. The saved state file is
  therefore the record. A report reproduces because its evidence was saved, not because the search is run again. Never
  re-run retrieval to rebuild a report you already have.
- **The evidence is cited, not copied.** Each `legal_points` entry carries `evidence`, a list of pointers into the keys
  Agents 1 and 2 already wrote: `{"key": "personal_data_fields", "index": 2, "source": "models/user.py", "line": 12}`,
  `{"key": "answers", "index": 0, "part_id": "legal_basis"}`, or `{"key": "consent_signals"}` for a point that rests on
  the key itself. **Resolve them with `rag.pointers.resolve(state, pointer)`** — import that module rather than writing
  a second resolver, or a pointer resolves one way here and another way there. Every pointer resolved when Agent 3
  wrote it; if one dangles now, an earlier key has been edited, which the pipeline forbids.
- **`legal_matches` is the complete record, and you read all of it.** It holds every paragraph retrieval found, each
  with a stable `id`, its `rank` within its own point and its `relevance_score`. Nothing names a subset of it: token
  limits are not a constraint on this project, so read the whole list and let your relevance gate decide what to cite.
  - **There is no context budget, and `legal_retrieval` carries no `selected`, `context_tokens` or
    `dropped_for_context`** (removed 2026-09-21). They were an optional default nothing depended on, and they misled:
    a reader who saw `selected: 29` beside 57 paragraphs concluded that only 29 counted. Reading a subset in place of
    `legal_matches` would silently drop paragraphs that were found, which is the failure the append decision ended.
- **An empty `legal_unmatched` does not mean every article sent is relevant.** It means only that, for each point, two
  rankings agreed on something. Agent 3 retrieves without a reranker, so `relevance_score` is the reciprocal rank
  fusion score: it measures how far the vector and keyword rankings agree, not whether an article applies. Measured
  over the three fixtures, 220 candidates: every point's top three scores between 0.029 and 0.045 whether its articles
  are right or wrong. `MIN_RELEVANCE` is set just above what one appearance in one ranking can reach, so it drops what
  nothing agreed on and nothing else. **Judging relevance is yours.**
- **Expect roughly half the articles sent for a point to be wrong.** Measured on Flask-O-shop, a public repo nothing
  was tuned against: of 69 paragraphs across 14 points, **32 were right, 9 defensible and 28 wrong**. broken_shop, the
  fixture the scanner was built on, gives 34 right, 8 defensible and 18 wrong of 60 across 12 points — the same rate,
  which is why the unseen number is the honest one to plan against. That is the intended trade: a missing article
  cannot be recovered downstream, a wrong one can be dropped, so Agent 3 is deliberately liberal, and five paragraphs
  a point are kept rather than three so that **every point arrives with at least one correct article**. **The relevance
  gate in your plan is not optional — it is what makes this output usable.** Cite an article only after reading the
  paragraph against the point's own evidence.
- **Two known false matches to expect.** **IR Article 30** and **LAW Article 27**, both on collecting and processing
  data for scientific, research or statistical purposes, match plain identifier fields repeatedly: `email`, `phone`
  and `date_of_birth` all drew one. Their wording about processing "without the consent of the Data Subject" reads
  like a lawful-basis article to an embedding. Neither applies to an online shop, and neither is scoped out: the
  purpose answer is free text, so nothing in Python can decide it. `lead_in` makes them visible — LAW 27(3) arrives
  with "Personal data may be collected or processed for scientific, research, or statistical purposes without the
  consent of the Data Subject in the following cases:" above it.
  - **LAW Article 10(3) was the third, and is now excluded at retrieval scope** (2026-09-21). It took rank 1 on admin
    endpoints, on both `POST /admin/add` and `POST /admin/edit/<type>/<id>` on Flask-O-shop: an admin route is not a
    public entity, and the word "admin" was doing the work. See the two scopes below.
- **Two article sets are excluded before the search runs, and `legal_retrieval` records both with the rule that
  decided each.** They sit beside `cross_border_scope` and work the same way, in all three places a scope applies:
  the vector half, the keyword half, and the cross-reference map, which would otherwise walk an excluded paragraph
  back in under an article that is otherwise fine. Both are at `(doc, article, paragraph)`, not whole articles.
  - **`authority_scope` — the Competent Authority's own powers, always.** 28 paragraphs across LAW 30, 33, 35(2–3),
    36(2), 37, 42, IR 32(4), 33(6), 34, 35, 36(3), 37 and TRANSFER 3, 4(4), 8: who supervises, who licenses, who
    inspects, who handles complaints. No founder answer can make any of it land on a controller. **The penalties are
    deliberately not in it** — LAW 35(1) and 35(4), LAW 36(1), LAW 38(1) and 38(2) all fall on the violator, and a
    founder needs to read them.
  - **`public_entity_scope` — articles only a Public Entity owes, conditionally.** LAW 6(3), 10(3), 15(3), 39 and
    IR 21. Excluded when the founder's `legal_basis` answer is anything but `public_entity`; kept when it is that, and
    **kept when the question was not answered** — unanswered stays liberal, on the same rule as the cross-border
    scope. `public_entity_scope.applied` says which happened.
  - Articles that name a Public Entity but bind a private controller are **not** excluded, and the list was checked by
    hand: LAW 9(1), LAW 25, IR 4(4), IR 16(1), IR 31 and IR 32(1).
- **When `cross_border_scope` fires, nothing about transfer arrives. Read that as satisfied, not as
  unchecked.** The scope excludes LAW 29 and the whole Transfer Regulation when Agent 1's `regions`
  place every region a point names inside the Kingdom, in all three places a scope applies. So a
  point whose data stays in Saudi Arabia arrives with no cross-border article at all, and Agent 3
  cannot tell you the difference between "this duty is met" and "nobody looked".
  - **Issue cross-border as satisfied yourself, and cite LAW 29 by direct lookup.**
    `rag.store.get_article("LAW", 29)` returns all four paragraphs, and
    `legal_retrieval.cross_border_scope` records that the exclusion fired and on what rule. The
    facts you need are already decided in Python: every storage hint's `regions` carries a `status`
    of `in_kingdom` with its city. You do not need Agent 3 to deliver the article to cite it.
  - **Why it matters to a founder.** "Your data stays in Saudi Arabia, so Article 29 is met" is
    worth saying, and it is the only compliant answer a scan can ever positively confirm. Silence in
    its place reads as an unchecked gap in a report whose whole purpose is to separate the two.
  - **Found by the hand labelling of clean_shop** (2026-09-21): 3 of its 7 points carry a
    hand-labelled `right` LAW 29 that Agent 3 can never deliver, because that repo's regions all
    resolve to `me-central2` in Dammam. The labeller and the scope agree on the fact and disagree
    on whether a satisfied duty is still cited; the labels record it as an open conflict and Agent 3
    was deliberately left alone. `evaluation/agent3/labels/clean_shop.json` holds both.

- **One point is curated, not searched: the legal basis the founder claimed.** Agent 3 attaches the article behind
  their `legal_basis` answer directly, because a search will not reliably find it — the queries are written from the
  scan's evidence, not from the answer, and on clean_shop the founder answered `contract_or_law` while LAW 6(2)
  appeared nowhere. Its `finding_ref` is `"legal basis answered: <choice>"` and its `evidence` is a pointer to the
  answer itself.
  - **It says three times that it was not searched:** the point's `query_builder` is `"curated"`, its `queries` is
    `[]`, and each of its matches has `found_by: ["curated"]`.
  - **`relevance_score` is `null` on a curated match. That means nothing ranked it — not that the score is missing,
    and never that it is low.** Real fusion scores run about 0.028 to 0.057, so a stand-in of 1.0 would have made a
    curated article look twenty times more relevant than anything retrieved, and anything sorting by score would have
    put them first for the wrong reason. Sort curated matches by `rank` within their point, or keep them apart.
  - The mapping, read against the indexed chunks on 2026-09-21: `consent` → LAW 5(1) + IR 11(1); `contract_or_law` →
    LAW 6(2); `users_interest` → LAW 6(1) + IR 14; `legitimate_interest` → LAW 6(4) + IR 16(1) + IR 16(3);
    `public_entity` → LAW 6(3); `none_apply` and `not_sure` → LAW 5(1), because consent is the rule that governs when
    no other ground applies. **IR 14 and IR 16, behind two of Agent 2's legal-basis options, had never been checked
    against the text; both hold.** IR 16(3) is worth reading closely: it requires a documented assessment before
    processing for legitimate interest, which most founders will not have.
- **A per-point count is not a per-vendor count.** Agent 1 reports a package once per dependency file it appears in, so
  one vendor can become two points: on Flask-O-shop, `stripe` is found in both `Pipfile:22` and `requirements.txt:34`
  and arrives as `stripe at Pipfile:22` and `stripe at requirements.txt:34`, each with its own articles and its own
  founder answer. They are the same Stripe. Count vendors by package name before reporting "two vendors receive
  personal data". This is an Agent 1 limit, recorded here because it lands in your input.
- **`lead_in` is how a cited sub-paragraph can be read at all.** LAW 13(1) is "The legal basis for collecting their
  Personal Data." and nothing more; the sentence that makes it a duty is a sibling chunk, and it travels in `lead_in`.
  Twenty per cent of the corpus is a paragraph of that kind.
- **A cross-referenced article arrives with its words** (restored 2026-09-21). Each
  `legal_matches[].related[].paragraphs[]` entry carries both its `paragraph` number and its `text`, so no lookup is
  needed. The text was stripped for a while to fit a context budget that no longer exists, and a citation whose words
  have to be fetched is one a reader cannot read. A partner came from the hand-approved map rather than from search,
  so it has `"source": "cross_ref"` and no relevance score: it is context for the paragraph it sits under, not an
  answer to the point. Expect repetition — LAW 13 is a partner under several points, with all of its paragraphs each
  time — so collapse it in a view rather than printing it in full every time.
- **`legal_retrieval` says how the evidence was produced** — embedding model and index hash, the query model and its
  settings, the first stage, the floor, the reranker (`null` today) and the cross-border scope. `query_builder` is
  recorded **per point**, not once for the run: the model's builder falls back to the templates on any error, and a
  template query reaches different articles from a written one.

## Not covered by these fixtures

These are tested with small inline cases in `tests/test_<module>.py` instead of growing the fixtures:

- **Alembic migrations:** columns from multi-line `create_table` and from `add_column`.
- **SQLAlchemy 2.0 models:** `Mapped[...]` annotations, whether or not they're assigned `mapped_column(...)`.
- **Core tables:** several columns defined on one line.
- **Field-name variants:** `nationalId`, `national-id`, `natid`, `id_number`.
- **Arabic-script names:** with and without the article, with hamza variants, and with the owner after the thing owned.
- **All three `confidence` levels**, plus keys, flags, hashed values and natural keys.
- **Person's records:** each record name raised in review, Arabic record names (singular, plural, with the article, and two-word names), and a record recognised by its own `high` column (`Booking`) without that spreading to the next class in the file.
- **Storage hints:**
  - Terraform, docker-compose, Kubernetes manifests (including an env value named on the line before), `serverless.yml`, a Dockerfile and `vercel.json`
  - Fallback regions in Python and JavaScript
  - Loopback, unspecified, container, cluster, placeholder and private hosts
  - Storage services with no region in the host, and object-storage URIs
  - Commented-out lines, Markdown headings, and names that only look like regions or buckets
- **Region resolution:** every provider in the tables, AWS against Alibaba `me-central-1`, announced codes, zone suffixes, an Oracle ID that contains a Tencent ID, and a provider named on the line, in the Terraform block or in the file.

- **SDKs:**
  - Requirements files with extras, markers, URLs and comments; `requirements/` folders; and test-only requirement files
  - `pyproject.toml`: `[project]`, optional dependencies, dependency groups, uv and Poetry groups
  - `Pipfile` categories
  - `package.json`: dependency sections versus other objects, one-line files and a malformed file
  - `setup.py`: module-level lists, `+`, extras, `tests_require`, dependencies out of line order, and a file that isn't Python 3
  - `setup.cfg`: dangling and `;`-separated lists, comments, test extras and `tests_require`
  - Manifests inside test code
  - The confirmed Saudi and Gulf vendor packages, next to community packages with the same vendors' names that must not be reported

- **Consent:**
  - Comments by file type: Python comments and docstrings, `#` in config (and a `#` inside a value or quotes that isn't one), `//` and `/* */` in JavaScript, `<!-- -->` and Jinja `{# #}` across lines, SQL `--`, and a Python 2 file read line by line
  - Skipped repeats: Python imports, relationships and foreign keys, reads inside and outside a condition, f-string placeholders, and JavaScript imports
  - `ui_prompt` and `policy_doc`: a form and label spanning lines, a component's `<Checkbox>`, a footer link, and an unquoted URL in JSX
  - `server_check`: a condition, a comparison, a decorator, `assert` and its message, the `return` in an `else`, `abort()` and `raise`
  - `storage`:
    - models recognised by their base, `__tablename__` or a `Column`
    - Alembic tables and columns
    - model records created in another file
    - object-storage calls, and storage names in code, keyword arguments and config
    - `storage` winning over `server_check` on one line
  - `other`: a Pydantic field, a requirements entry, an i18n string, a consent-named function and argument
  - Spellings: camelCase, upper snake case, endings, whole words, Arabic prefixes, alef and ta marbuta spellings, and موافق and الموافقة not matching
  - Policy pages, an index page named by its folder, and a `Terms.jsx` component that isn't cut to one line
  - Legal, documentation and test files skipped, while requirements files are still read
  - JavaScript and TypeScript `server_check`:
    - recognised: a Next.js route, a server action returning an error, and an Express handler with a body on the next line, a 4xx status and a returned redirect
    - not recognised: a browser handler's bare `return`, a condition on consent being present, an environment check, a condition that doesn't name consent, a condition split over two lines, a component, and a PHP file

- **Endpoints:**
  - Route decorators: `route()` with and without `methods` (lower-case too), `get`, `put`, `patch` and `delete`, an `async` handler, a route nested in `create_app()`, and a path that isn't a literal on a Blueprint with a `url_prefix`
  - Methods: `GET` beside `POST` in one list and as stacked decorators, two collecting methods plus a repeat, and a `GET` or `DELETE` with and without request input, including a `GET` that reads only headers and cookies
  - Flask files only: a FastAPI route, a file importing only a Flask extension, `import flask` with `flask.request`, and an aliased `request`
  - A file importing nothing from Flask: microblog's `app/api/tokens.py` layout warned about beside a `users.py` that is read; a FastAPI route, `add_url_rule`, `add_resource` and a class route warned about; non-route decorators (a login loader, an error handler, a CLI command, a task and a cache) and test code staying quiet; and the same layout added to a copy of broken_shop, through `scan_repo`
  - Pagination keys: `GET` and `DELETE` routes reading only them through `.get()`, a subscript and `in`; a mix with a real key; `POST` and `PATCH` routes reading only them or nothing at all; and input taken whole, held in a name, read with a computed key or under another spelling
  - `fields_accepted`:
    - found: every kind of request input, names, the walrus operator, annotations, nested values, loops, comprehensions, if-else expressions, `json.loads`, membership tests, first-read order, repeats, and a name bound after its first use in the walk
    - not found: `os.environ`, headers, cookies, the session, written or deleted keys, a membership test on a value or a loop's item, computed keys, and a helper outside the handler
  - `auth_required`: auth decorators under and above the route decorator, called and uncalled, Flask-JWT-Extended and Flask-HTTPAuth with `optional=True`, a role, unrelated decorators, and one auth decorator between two routes
  - `url_prefix`, beyond broken_shop's registration in another file:
    - added: the Flask tutorial layout (`from . import auth`, then `auth.bp`), with one blueprint's own prefix and one registration's; the Flask Mega-Tutorial layout under `src/`, with aliased imports, a trailing slash and a registration overriding the blueprint's own prefix; a nested blueprint registered twice, once inside an `if`; and an empty path
    - left out and warned about: a prefix from config, `**options`, a loop that passes `url_prefix`, one name imported twice, a route on a function parameter, blueprints registered on each other, and imports that loop
    - no warning for a route on the Flask app itself, or for any fixture
  - Warned about: `add_url_rule`, `add_resource`, a route on a class, `methods` that isn't a literal list, a Python 2 file and a line with U+FFFD
  - A token in a route path redacted, and test code skipped

- **Labelling (interpret.py), offline, through the real `openai` client and an httpx `MockTransport`:**
  - the request's settings (gpt-5.6-luna, temperature 0, `reasoning_effort` `none`, the strict JSON schema written out by hand), its exact payload for broken_shop, and no request when there's nothing to label
  - a strict-schema refusal reported as one and not retried, and the model each reply reports logged
  - labels matched by id, not position, with nothing else in the state changed
  - replies refused whole: a finding added, dropped, or labelled twice while another isn't; a changed source or line, including a line turned into a string or a float; an id never sent; a label outside the contract; an empty implication; a fourth key such as `purpose_guess` or `confidence`; a key such as `collection_endpoints` or `unknowns`; and a reply that isn't a JSON object
  - a merge that changes a finding, caught after the reply passed
  - retries for rate limits, server errors, timeouts, dropped connections and malformed JSON, stopping at the third attempt, and none for a bad key, a bad request or a reply cut off
  - the second redaction check stopping the request without logging the secret
  - `label_basis` and `unknowns` on every path, and E10's forced cases

Not covered yet:

- DigitalOcean region codes (`fra1`, `ams3`), and Vercel's anywhere but `vercel.json`
- MongoDB Atlas region names (`EU_WEST_1`), Google Cloud multi-regions (`EU`, `US`) and Azure display names (`West Europe`)
- Message brokers (`amqp://`, Kafka) as storage hosts

## For teammates writing skills

Measured on 2026-09-15 with the `preflight-rules` skill. The runs used fresh headless Claude Code sessions started from the repo root, with user plugins and hooks switched off (`--setting-sources project,local`), which is close to a plain install. Five realistic prompts ran three times each, alongside unrelated controls.

| Description | Fired | Fired on controls |
|---|---|---|
| "Use when working on the Preflight repo scanner (Agent 1) or what it produces - …" | 8 of 15 | 0 of 1 |
| "Use when answering a question about, checking, planning or changing anything in preflight/ (…), before reading its code - … - even when the answer looks like a quick read of the code." | 15 of 15, each time as the first tool call | 0 of 2 |

- Only the description changed. Every miss was a quick lookup, such as checking whether redaction already handles a key or saying what EXPECTED.md should list, where the session went straight to reading code.
- The wording that fired every time names the moment (before reading the code) and the kinds of task (questions and checks as well as changes).
- Test a new skill in a fresh session. A subagent launched from a session that was already running can't see skills created after that session started, so it can't tell you whether one fires.
- When the skill didn't fire, the session still had the same rules from the project's standing instructions, and every answer followed them. The skill is a second layer, not the only one.
