# The 20-article sample: labels against Claude

**This is a consistency check, not an independent agreement check.** The blind hand-marking
by a second person was not done -- there was no time -- so the second set of marks here is
Claude's, produced in the same session that had already reviewed all 21 signed labels point by
point. The label column was withheld from the view while the marks were written, and the marks
are in `claude_marks.json`, but that seal is procedural: it does not remove what the session
had already read. **Do not present this as human inter-rater agreement.** What it can show is
whether the signed labels are internally consistent with a careful second reading of the same
articles, and in which direction they differ.

The rows are drawn by `scripts/sample.py`, seeded with the index's `chunks_hash`, so the same
corpus and the same output always give the same 20 and a rerun cannot fish for a flattering
set. 6 retrieved from broken_shop, 5 from clean_shop, 5 from Flask-O-shop, plus 2 curated
matches and 2 cross-reference partners.

## The rows

| id | repo | point | citation | rank | score | labels | Claude | agree |
|---|---|---|---|---|---|---|---|---|
| S01 | clean_shop | `CLOUD_SQL_INSTANCE=clean-shop-prod:me-centra` | Implementing Regulation, Article 17(1) | 3 | 0.0310 | defensible | defensible | yes |
| S02 | broken_shop | `phone at models/user.py:11` | Implementing Regulation, Article 8(1) | 4 | 0.0487 | defensible | defensible | yes |
| S03 | broken_shop | `mixpanel at requirements.txt:4` | Transfer Regulation, Article 4(3) | 1 | 0.0586 | right | right | yes |
| S04 | flask_o_shop | `stripe at Pipfile:22` | Transfer Regulation, Article 7(2) | 1 | 0.0323 | right | right | yes |
| S05 | flask_o_shop | `stripe at Pipfile:22` | Transfer Regulation, Article 4(2) | 4 | 0.0312 | right | right | yes |
| S06 | broken_shop | `boto3 at requirements.txt:5` | Transfer Regulation, Article 4(2) | 2 | 0.0315 | right | right | yes |
| S07 | clean_shop | `GCS_BUCKET=clean-shop-consent-receipts at .e` | Implementing Regulation, Article 8(2) | 4 | 0.0308 | wrong | defensible | **NO** |
| S08 | broken_shop | `S3_BUCKET=broken-shop-signups at .env.exampl` | PDPL Law, Article 13(4) | 3 | 0.0315 | wrong | defensible | **NO** |
| S09 | flask_o_shop | `phone at app/db_models.py:12` | Implementing Regulation, Article 22(3) | 2 | 0.0406 | wrong | wrong | yes |
| S10 | flask_o_shop | `POST /stripe-webhook at app/__init__.py:208` | Implementing Regulation, Article 27 | 3 | 0.0297 | wrong | wrong | yes |
| S11 | broken_shop | `phone at models/user.py:11` | Implementing Regulation, Article 30 | 1 | 0.0857 | wrong | wrong | yes |
| S12 | clean_shop | `legal basis answered: consent` | Implementing Regulation, Article 11(1) | 2 | null | not labelled | right | -- |
| S13 | broken_shop | `legal basis answered: contract_or_law` | PDPL Law, Article 6(2) | 1 | null | not labelled | right | -- |
| S14 | flask_o_shop | `email at app/db_models.py:11` | Implementing Regulation, Article 28(2) | partner | null | wrong | wrong | yes |
| S15 | broken_shop | `mixpanel at requirements.txt:4` | Implementing Regulation, Article 17(2) | 5 | 0.0426 | defensible | right | **NO** |
| S16 | clean_shop | `CLOUD_SQL_INSTANCE=clean-shop-prod:me-centra` | Implementing Regulation, Article 17(2) | 1 | 0.0312 | defensible | defensible | yes |
| S17 | clean_shop | `POST /api/account/email at app/routes.py:50` | PDPL Law, Article 4 | partner | null | defensible | defensible | yes |
| S18 | clean_shop | `email at models/user.py:12` | PDPL Law, Article 18(2) | 5 | 0.0325 | defensible | defensible | yes |
| S19 | flask_o_shop | `no consent mechanism found` | Implementing Regulation, Article 28(2) | 5 | 0.0306 | wrong | wrong | yes |
| S20 | clean_shop | `email at models/user.py:12` | Implementing Regulation, Article 30 | 2 | 0.0541 | wrong | wrong | yes |

## Agreement

- **20 rows, 18 comparable.** The 2 curated matches have no label: the harness never
  scores a curated point, and `tests/test_checklists.py` checks it exactly instead.
- **Raw agreement: 15/18 = 83.3%.**
- **Cohen's kappa: 0.748** (agreement expected by chance 0.340).
- labels: 6 defensible, 4 right, 8 wrong
- Claude: 7 defensible, 5 right, 6 wrong

Confusion, labels down and Claude across:

| labels \ Claude | right | defensible | wrong |
|---|---:|---:|---:|
| right | 4 | 0 | 0 |
| defensible | 1 | 5 | 0 |
| wrong | 0 | 2 | 6 |

**Every disagreement runs one step in the same direction: Claude marks more generously.**
No pair crosses right against wrong, and Claude never marked something down that the labels
marked up. That is the bias to expect from a marker who has seen the system's output, and it
is the reason this is reported as a consistency check rather than as validation.

## The disagreements in full

### S07 -- Implementing Regulation, Article 8(2) (clean_shop)

- **point:** `GCS_BUCKET=clean-shop-consent-receipts at .env.example:8`
- **evidence:** GCS_BUCKET=clean-shop-consent-receipts — .env.example:8
- **the founder said:** (nothing on this point)
- **labels: wrong** · **Claude: defensible**
- **Claude's reason:** IR 8(2) is the mechanics of destroying data once destruction is due; this point turns on what the consent-receipts bucket is and where it sits.

> When destroying Personal Data, the Controller shall take the following steps: a) Take appropriate
measures to notify other parties to whom the Controller has disclosed such Personal Data and request
their Destruction. b) Take the appropriate measures to notify the individuals to whom the Personal
Data have been disclosed by any means and request their Destruction. c) Destroy all copies of the
Personal Data stored in the Controller's systems, including backups, in accordance with relevant
regulatory requirements.

### S08 -- PDPL Law, Article 13(4) (broken_shop)

- **point:** `S3_BUCKET=broken-shop-signups at .env.example:6`
- **evidence:** S3_BUCKET=broken-shop-signups — .env.example:6
- **the founder said:** (nothing on this point)
- **labels: wrong** · **Claude: defensible**
- **Claude's reason:** The notice duty about data leaving the Kingdom follows from a transfer; a bucket name with no region on it does not itself impose it.

> **Lead-in.** When collecting Personal Data directly from the Data Subject, the Controller shall
take appropriate measures to inform the Data Subject of the following upon Collection:

> The entities to which the Personal Data will be disclosed, the capacity of such entities, and
whether the Personal Data will be transferred, disclosed or processed outside the Kingdom.

### S15 -- Implementing Regulation, Article 17(2) (broken_shop)

- **point:** `mixpanel at requirements.txt:4`
- **evidence:** mixpanel — requirements.txt:4
- **the founder said:** vendor_data_location (item_1): outside_saudi_arabia, United States, Mixpanel's default
- **labels: defensible** · **Claude: right**
- **Claude's reason:** Mixpanel is a Processor receiving personal data abroad, so the duty to instruct it and to act on its breaches is the central duty for a vendor point.

> The Controller shall issue clear instructions to the Processor, and in case of any violation of
the Controller's instructions or any applicable laws in the Kingdom, the Processor shall notify the
Controller in writing without undue delay.

## What was not done

The plan was for the team to mark these 20 by hand, without seeing Claude's marks, and for
kappa to be computed between two people. That step was dropped for time. Until it happens,
the evaluation has **one human reviewer and no independent agreement measurement.** The gap is
recorded in `preflight/STATUS.md`.

