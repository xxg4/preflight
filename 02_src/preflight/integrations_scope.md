# integrations.py: scope (decided against)

**Decided against on 2026-09-15.** Neither `integrations.py` nor the `third_party_apis` contract key will be built. The reasons:
- Nafath, Yakeen and Absher publish no hosts, because access requires a contract with Elm or SDAIA. Any rule would come down to guessing variable names.
- KYC resellers such as azakaw and Paylink front Nafath through their own APIs, so no code rule could see those integrations.
- An empty `third_party_apis` would read as "no identity integration", which is a silent false negative.

Instead, Agent 2 asks the founder whenever Agent 1 reports a national ID (see `preflight/STATUS.md`), and `tests/EXPECTED.md` records the limit. This file stays in the repo for the three confirmed hosts in section 2 and the sourcing behind them. The scope as written on 2026-09-15 follows unchanged.

## Recommendation
- **Question first, rule second.** Agent 2 should always ask about government identity services, whatever Agent 1 finds. The integrations that handle national IDs are the ones code evidence is worst at showing.
- **integrations.py is worth building only with a new contract key,** `third_party_apis`. It should use two signals: verified vendor-exclusive hosts, and distinctive product names used as configuration keys.
- **No host rules for Nafath, Yakeen or Absher.** Their hostnames aren't public, so that table would be empty or guessed.

## 1. Signals and how reliable each is
| Signal | Example | Precision | Recall | Use |
|---|---|---|---|---|
| Verified vendor-exclusive host as a value | `https://api.taqnyat.sa/v1/messages` in code or config | High | Medium: only vendors with public hosts | Yes |
| Host on a shared platform | `eu-test.oppwa.com` (ACI PAY.ON, used by HyperPay and other gateways) | Medium: names the platform, not the vendor | Medium | Yes, reported as the platform |
| Distinctive product name as a config key or environment read | `NAFATH_CLIENT_ID=`, `os.environ["YAKEEN_USERNAME"]` | High | Low: developers can name keys anything or use a vault | Yes; the only code signal for identity services |
| Vendor-specific endpoint path alone | `/rest/SMS/messages`, `/oauth/token`, `?wsdl` | Low: paths repeat across vendors | Low | Only to support another signal on the same line |
| Vendor domain, SDK or repo URL in a comment or README | `# see elm.sa docs` | None: says someone looked, not that the app calls it | n/a | No (same reasoning as E5 and the storage comment rule) |

## 2. Vendors, checked against vendor docs only on 2026-09-15
**Hosts confirmed:**
| Vendor | Host | Purpose | Source |
|---|---|---|---|
| Taqnyat | `api.taqnyat.sa` | communications | dev.taqnyat.sa/en/doc/sms/: "All URLs resources in the SMS documentation have the base URL https://api.taqnyat.sa/" |
| Unifonic | `el.cloud.unifonic.com` | communications | unifonic.readme.io/reference/sms-api (`/rest/SMS/messages`); same URL in docs.unifonic.com articles |
| HyperPay | `eu-test.oppwa.com` (test) | payments | hyperpay.docs.oppwa.com/tutorials/integration-guide. The live host isn't quoted on any HyperPay page read. oppwa.com is shared with other ACI PAY.ON gateways. |

**Portal confirmed, but request hosts need registration:**
- **Elm (Rabet, rabet.sa):** lists Nafath and 65 other APIs; documentation requires sign-in.
- **Wathq (developer.wathq.sa):** commercial registration and National Address (Saudi Post / SPL); documentation requires sign-in.
- **SPL National Address portal (api.address.gov.sa):** public pages point to an API-management portal, with no request host.
- **ZATCA Fatoora:** the developer portal is sandbox.zatca.gov.sa. Its manual was too large to read, so no host is confirmed. Data is mostly business, not personal.

**Not confirmed, and why:**
- **Nafath:** the integration guide goes to onboarded service providers, and the only public copies are third-party uploads. KYC intermediaries (azakaw, Paylink) resell Nafath through their own APIs, so a founder using one has no Nafath string in code at all.
- **Yakeen, Absher:** contracted Elm services with no public technical documentation.
- **Msegat:** the vendor's API docs are a JavaScript-only Postman page and a PDF that couldn't be read here. The commonly quoted `www.msegat.com/gw/sendsms.php` comes from community code only.
- **SADAD (Saudi):** no public merchant API; integrations go through banks and PSPs such as PayTabs. The name also belongs to an unrelated Qatari gateway (developer.sadad.qa).

## 3. The false-alarm line
Evidence counts only when both are true:
1. It sits in application code or config: not a comment, not Markdown or docs, and not test code (E6's test-file rule).
2. It is either a verified vendor-exclusive host used as a value (URL literal, host setting, WSDL address), or a distinctive product name as a whole token in a config key or environment lookup.

An empty key in `.env.example` (`NAFATH_CLIENT_ID=`) counts, because the app is built to use the service. None of these count:
- company names alone (`elm.sa`, "Elm", "SPL")
- names that collide: `ELM` is also a programming language (`ELM_HOME`, `elm.json`); `SADAD` is two unrelated companies; `NAFATH` alone is fine
- generic OAuth or SOAP paths
- hosts in tests or mocks

A shared-platform host reports the platform ("ACI PAY.ON gateway"), not a vendor, unless a vendor product name appears in the same file.

## 4. Output shape
- `third_party_sdks`: rejected. `package` would stop meaning an installable dependency, which is the silent reinterpretation you ruled out.
- `storage_hints`: rejected. It says where data lives; an identity lookup isn't storage.
- **Recommended: a new top-level key.** It mirrors `third_party_sdks`, so Agents 2–5 can reuse their SDK handling:
```python
"third_party_apis": [
  {
    "vendor": str,               # from the keywords.py table, never inferred: "Taqnyat", "Nafath"
    "source": str,
    "line": int,
    "signal": str,               # the line, stripped, secrets redacted
    "purpose_guess": str,        # "auth" | "payments" | "communications" | "identity_verification" | "unknown"
    "data_leaves_country": str   # LLM-set; "" from the finder
  }
]
```
`identity_verification` is the one new enum value, for lookups that return a person's government record (Yakeen). Nafath fits the existing `auth`, since E3 defines it as an external identity provider.

## 5. Agent 1 or an Agent 2 question
The case for Agent 2 is strong:
- Identity vendors publish no hosts, so an Agent 1 rule would be name-only, and blind to integrations through an intermediary.
- Onboarding with Elm or SDAIA is contractual, so a founder knows whether they have it.
- Agent 1 already reports the underlying data: `national_id` columns (fields.py) and, from tool 6, `national_id` in `fields_accepted`. Agent 2 can ask a targeted question from that evidence: "You collect national IDs at models/user.py:12. Do you verify them through Nafath, Yakeen, Absher or a KYC provider?"
- An empty `third_party_apis` must never read as "no identity integration", and a question can't be misread that way.

Agent 1 still adds line-cited proof when contractors built something the founder doesn't know about, and for vendors with public hosts (Unifonic, Taqnyat, HyperPay).

**Recommendation:**
- Add the Agent 2 question now; it needs no contract change.
- Build integrations.py only if the team accepts `third_party_apis`.
- Keep its identity coverage to product-name configuration keys.

## If approved: build notes
- Same conventions as storage.py: `paths.is_test_file`, the comment skip, `redact()` on `signal`, a WARNING on U+FFFD, and a vendor table in keywords.py with a source per entry.
- Neither fixture integrates with these vendors, so both must produce `[]` (the clean_shop gate). Add inline cases for each signal and each exclusion in section 3.
