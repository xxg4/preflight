# Points to label: Flask-O-shop

14 points. Rules: `eval/MARKING_GUIDE.md`. The articles are in `data/chunks.jsonl`.

## 1. name at app/db_models.py:10

- kind: `personal_data_field` · topic: `identifier`

**Rests on**

- name app/db_models.py:10 — `name = db.Column(db.Text, nullable=False)`

**The founder answered**

- Where are people asked for consent? → **not_yet** (People aren't asked yet)
- Where is that consent checked on the server? → **not_yet** (It isn't checked yet)
- Where is the record stored? → **not_yet** (It isn't stored yet)
- What is it used for? Name each use. → **Selling products online: creating customer accounts, taking payment, and emailing order confirmations.**
- Which legal basis do you rely on to process it? → **contract_or_law** (It's necessary to fulfil a contract with the user, or required by another law)
- How long do you keep it? → **until_account_closed** (Until the person closes their account)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 2. email at app/db_models.py:11

- kind: `personal_data_field` · topic: `identifier`

**Rests on**

- email app/db_models.py:11 — `email = db.Column(db.String(50), nullable=False)`

**The founder answered**

- Where are people asked for consent? → **not_yet** (People aren't asked yet)
- Where is that consent checked on the server? → **not_yet** (It isn't checked yet)
- Where is the record stored? → **not_yet** (It isn't stored yet)
- What is it used for? Name each use. → **Selling products online: creating customer accounts, taking payment, and emailing order confirmations.**
- Which legal basis do you rely on to process it? → **contract_or_law** (It's necessary to fulfil a contract with the user, or required by another law)
- How long do you keep it? → **until_account_closed** (Until the person closes their account)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 3. phone at app/db_models.py:12

- kind: `personal_data_field` · topic: `identifier`

**Rests on**

- phone app/db_models.py:12 — `phone = db.Column(db.String(50), nullable=False)`

**The founder answered**

- Where are people asked for consent? → **not_yet** (People aren't asked yet)
- Where is that consent checked on the server? → **not_yet** (It isn't checked yet)
- Where is the record stored? → **not_yet** (It isn't stored yet)
- What is it used for? Name each use. → **Selling products online: creating customer accounts, taking payment, and emailing order confirmations.**
- Which legal basis do you rely on to process it? → **contract_or_law** (It's necessary to fulfil a contract with the user, or required by another law)
- How long do you keep it? → **until_account_closed** (Until the person closes their account)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 4. stripe at Pipfile:22

- kind: `third_party_sdk` · topic: `payments`

**Rests on**

- stripe Pipfile:22

**The founder answered**

- stripe (Pipfile:22) → **outside_saudi_arabia** (Outside Saudi Arabia (United States and Ireland, Stripe's default))

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 5. stripe at requirements.txt:34

- kind: `third_party_sdk` · topic: `payments`

**Rests on**

- stripe requirements.txt:34

**The founder answered**

- stripe (requirements.txt:34) → **outside_saudi_arabia** (Outside Saudi Arabia (United States and Ireland, Stripe's default))

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 6. POST /login at app/__init__.py:52

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /login app/__init__.py:52

**The founder answered**

- POST /login (app/__init__.py:52) → **open_by_design** (Open by design)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 7. POST /register at app/__init__.py:71

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /register app/__init__.py:71

**The founder answered**

- POST /register (app/__init__.py:71) → **open_by_design** (Open by design)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 8. POST /add/<id> at app/__init__.py:127

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /add/<id> app/__init__.py:127

**The founder answered**

- POST /add/<id> (app/__init__.py:127) → **checked_elsewhere** (Signed-in users only, checked where the scan couldn't see (Checked inside the handler with current_user))

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 9. GET /search at app/__init__.py:174

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- GET /search app/__init__.py:174

**The founder answered**

- GET /search (app/__init__.py:174) → **open_by_design** (Open by design)

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 10. POST /create-checkout-session at app/__init__.py:190

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /create-checkout-session app/__init__.py:190

**The founder answered**

- POST /create-checkout-session (app/__init__.py:190) → **checked_elsewhere** (Signed-in users only, checked where the scan couldn't see (Checked inside the handler before the session is created))

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 11. POST /stripe-webhook at app/__init__.py:208

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /stripe-webhook app/__init__.py:208

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 12. POST /admin/add at app/admin/routes.py:22

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /admin/add app/admin/routes.py:22

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 13. POST /admin/edit/<string:type>/<int:id> at app/admin/routes.py:42

- kind: `collection_endpoint` · topic: `collection_endpoint`

**Rests on**

- POST /admin/edit/<string:type>/<int:id> app/admin/routes.py:42

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

## 14. no consent mechanism found

- kind: `consent_signal` · topic: `consent`

**Rests on**

-

| mark | doc | article | paragraph | why |
|---|---|---|---|---|
| right |  |  |  |  |
| defensible |  |  |  |  |

