# Points to label: broken_shop

12 points. Rules: `eval/MARKING_GUIDE.md`. The articles are in `data/chunks.jsonl`.

## 1. email at models/user.py:10

- kind: `personal_data_field` · topic: `identifier`

**Rests on**

- email models/user.py:10 — `email = db.Column(db.String(255), unique=True, nullable=False)`

**The founder answered**

- Where are people asked for consent? → **not_yet** (People aren't asked yet)
- Where is that consent checked on the server? → **not_yet** (It isn't checked yet)
- Where is the record stored? → **not_yet** (It isn't stored yet)
- What is it used for? Name each use. → **Creating customer accounts, checking identity before an order ships, and product analytics.**
- Which legal basis do you rely on to process it? → **contract_or_law** (It's necessary to fulfil a contract with the user, or required by another law)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 2. phone at models/user.py:11

- kind: `personal_data_field` · topic: `identifier`

**Rests on**

- phone models/user.py:11 — `phone = db.Column(db.String(20), nullable=False)`

**The founder answered**

- Where are people asked for consent? → **not_yet** (People aren't asked yet)
- Where is that consent checked on the server? → **not_yet** (It isn't checked yet)
- Where is the record stored? → **not_yet** (It isn't stored yet)
- What is it used for? Name each use. → **Creating customer accounts, checking identity before an order ships, and product analytics.**
- Which legal basis do you rely on to process it? → **contract_or_law** (It's necessary to fulfil a contract with the user, or required by another law)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 3. national_id at models/user.py:12

- kind: `personal_data_field` · topic: `sensitive_identifier`

**Rests on**

- national_id models/user.py:12 — `national_id = db.Column(db.String(10), unique=True, nullable=False)`

**The founder answered**

- You collect national ID or Iqama numbers at models/user.py:12 and app/routes.py:19. Do you verify them with Nafath, Yakeen, Absher or a KYC provider? → **not_verified** (We don't verify them)
- Where are people asked for consent? → **not_yet** (People aren't asked yet)
- Where is that consent checked on the server? → **not_yet** (It isn't checked yet)
- Where is the record stored? → **not_yet** (It isn't stored yet)
- What is it used for? Name each use. → **Creating customer accounts, checking identity before an order ships, and product analytics.**
- Which legal basis do you rely on to process it? → **contract_or_law** (It's necessary to fulfil a contract with the user, or required by another law)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 4. date_of_birth at models/user.py:13

- kind: `personal_data_field` · topic: `identifier`

**Rests on**

- date_of_birth models/user.py:13 — `date_of_birth = db.Column(db.Date, nullable=False)`

**The founder answered**

- Where are people asked for consent? → **not_yet** (People aren't asked yet)
- Where is that consent checked on the server? → **not_yet** (It isn't checked yet)
- Where is the record stored? → **not_yet** (It isn't stored yet)
- What is it used for? Name each use. → **Creating customer accounts, checking identity before an order ships, and product analytics.**
- Which legal basis do you rely on to process it? → **contract_or_law** (It's necessary to fulfil a contract with the user, or required by another law)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 5. mixpanel at requirements.txt:4

- kind: `third_party_sdk` · topic: `analytics`

**Rests on**

- mixpanel requirements.txt:4

**The founder answered**

- mixpanel (requirements.txt:4) → **outside_saudi_arabia** (Outside Saudi Arabia (United States, Mixpanel's default))

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 6. boto3 at requirements.txt:5

- kind: `third_party_sdk` · topic: `cloud_storage`

**Rests on**

- boto3 requirements.txt:5

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 7. POST /api/v1/signup at app/routes.py:19

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /api/v1/signup app/routes.py:19
- email models/user.py:10 — `email = db.Column(db.String(255), unique=True, nullable=False)`
- phone models/user.py:11 — `phone = db.Column(db.String(20), nullable=False)`
- national_id models/user.py:12 — `national_id = db.Column(db.String(10), unique=True, nullable=False)`
- date_of_birth models/user.py:13 — `date_of_birth = db.Column(db.Date, nullable=False)`

**The founder answered**

- You collect national ID or Iqama numbers at models/user.py:12 and app/routes.py:19. Do you verify them with Nafath, Yakeen, Absher or a KYC provider? → **not_verified** (We don't verify them)
- POST /api/v1/signup (app/routes.py:19) → **open_by_design** (Open by design)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 8. DATABASE_URL=postgresql://[REDACTED]@broken-shop-db.cx7kq2m9p4ab.eu-west-1.rds.amazonaws.com:5432/shop at .env.example:4

- kind: `storage_hint` · topic: `cross_border`

**Rests on**

- DATABASE_URL=postgresql://[REDACTED]@broken-shop-db.cx7kq2m9p4ab.eu-west-1.rds.amazonaws.com:5432/shop .env.example:4 — regions: [{'region': 'eu-west-1', 'provider': 'aws', 'status': 'not_in_kingdom', 'detail': None}]

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 9. AWS_REGION=eu-west-1 at .env.example:5

- kind: `storage_hint` · topic: `cross_border`

**Rests on**

- AWS_REGION=eu-west-1 .env.example:5 — regions: [{'region': 'eu-west-1', 'provider': 'aws', 'status': 'not_in_kingdom', 'detail': None}]

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 10. S3_BUCKET=broken-shop-signups at .env.example:6

- kind: `storage_hint` · topic: `storage`

**Rests on**

- S3_BUCKET=broken-shop-signups .env.example:6

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 11. s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"), aws_access_key_id="[REDACTED]", aws_secret_access_key="[REDACTED]") at app/routes.py:15

- kind: `storage_hint` · topic: `cross_border`

**Rests on**

- s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "eu-west-1"), aws_access_key_id="[REDACTED]", aws_secret_access_key="[REDACTED]") app/routes.py:15 — regions: [{'region': 'eu-west-1', 'provider': 'aws', 'status': 'not_in_kingdom', 'detail': None}]

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 12. no consent mechanism found

- kind: `consent_signal` · topic: `consent`

**Rests on**

-

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

