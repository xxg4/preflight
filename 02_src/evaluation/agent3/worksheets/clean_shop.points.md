# Points to label: clean_shop

7 points. Rules: `eval/MARKING_GUIDE.md`. The articles are in `data/chunks.jsonl`.

## 1. email at models/user.py:12

- kind: `personal_data_field` · topic: `identifier`

**Rests on**

- email models/user.py:12 — `email = db.Column(db.String(255), unique=True, nullable=False)`

**The founder answered**

- What is it used for? Name each use. → **Creating customer accounts and sending order updates.**
- Which legal basis do you rely on to process it? → **consent** (We asked for and got the user's explicit consent)
- How long do you keep it? → **until_account_closed** (Until the person closes their account)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 2. google-cloud-storage at requirements.txt:5

- kind: `third_party_sdk` · topic: `cloud_storage`

**Rests on**

- google-cloud-storage requirements.txt:5

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 3. POST /api/signup at app/routes.py:23

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /api/signup app/routes.py:23
- email models/user.py:12 — `email = db.Column(db.String(255), unique=True, nullable=False)`

**The founder answered**

- POST /api/signup (app/routes.py:23) → **open_by_design** (Open by design)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 4. POST /api/account/email at app/routes.py:50

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /api/account/email app/routes.py:50
- email models/user.py:12 — `email = db.Column(db.String(255), unique=True, nullable=False)`

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 5. CLOUD_SQL_INSTANCE=clean-shop-prod:me-central2:clean-shop-db at .env.example:6

- kind: `storage_hint` · topic: `storage`

**Rests on**

- CLOUD_SQL_INSTANCE=clean-shop-prod:me-central2:clean-shop-db .env.example:6 — regions: [{'region': 'me-central2', 'provider': 'gcp', 'status': 'in_kingdom', 'detail': 'Dammam'}]

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 6. GCP_REGION=me-central2 at .env.example:7

- kind: `storage_hint` · topic: `storage`

**Rests on**

- GCP_REGION=me-central2 .env.example:7 — regions: [{'region': 'me-central2', 'provider': 'gcp', 'status': 'in_kingdom', 'detail': 'Dammam'}]

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 7. GCS_BUCKET=clean-shop-consent-receipts at .env.example:8

- kind: `storage_hint` · topic: `storage`

**Rests on**

- GCS_BUCKET=clean-shop-consent-receipts .env.example:8

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

