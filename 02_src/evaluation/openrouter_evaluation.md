# OpenRouter: tried on 2026-09-20, kept as the tested fallback

**Agent 1's labelling call goes to OpenAI directly, with key `OPENAI_API_KEY`.** It ran through OpenRouter for part of 2026-09-20 and came back the same day. The 2026-09-17 evaluation that first decided against OpenRouter is kept below, unchanged; this section records what that day's probing added to it, so the fallback can be taken again without redoing the work.

## If the OpenAI key dies: the tested recipe

**Temperature 0 does survive OpenRouter — just not on a GPT-5 model.** That corrects the 2026-09-17 conclusion, which probed `gpt-5.6-luna` alone and read its refusal as OpenRouter's. No GPT-5 slug there takes `temperature` (luna and `gpt-5.4-nano` both checked on 2026-09-20). `openai/gpt-4.1-mini` does, and it labels this repo correctly.

**The route, run live on 2026-09-20:** 3 runs per fixture, every `category` and `implication` matching EXPECTED.md, every reply from Azure, 2.6 to 3.9 seconds.

- **Model: `openai/gpt-4.1-mini`.** Not `gpt-4.1-nano`, which is cheaper and **failed on labels**: `phone` came back `other` in 3 of 3 runs, against the key's `identifier`. `gpt-4o-mini` passed too, and loses only for being the model this project moved off on 2026-09-17.
- **Base URL `https://openrouter.ai/api/v1`, key `SDA_OPENROUTER_T`.**
- **Provider pin, sent with every request: `{"zdr": true, "require_parameters": true, "allow_fallbacks": false}`.** All three carry weight, and `require_parameters` is the one that matters most: it refuses an endpoint that doesn't list `temperature`, instead of letting it drop the parameter silently, which is exactly how the 2026-09-17 probes lost temperature 0.
- **No `reasoning_effort`.** `gpt-4.1-mini` has none to turn off, and an unknown parameter fails `require_parameters`.
- **Timeout 90 seconds, not 60.** This route answered in seconds, but a 64-second cold start was seen on 2026-09-17, and a timeout costs a retry.
- **Check before using it for real:** OpenRouter's account-level prompt-logging opt-in can't be read through the API. Confirm in the dashboard, under privacy settings, that prompt logging is off.

Each of these is set out below: the exact `interpret.py` edits and the pins that follow them under "Taking the fallback: what changes", the probe table and the reasoning under "Probes" and "The route the fallback pins".

## What happened on 2026-09-20

1. **OpenAI direct stopped answering.** Every chat completion returned 429, `project_spend_limit_exceeded`: "Your project has reached its configured enforced spend limit." The key was still valid — `GET /v1/models` returned 200 with it — so this was a billing limit, not a dead key.
2. **The call moved to OpenRouter,** on the model and route in the table below. The full suite passed there, and so did three live runs per fixture, with every `category` and `implication` matching the answer key.
3. **The limit stopped blocking calls the same day,** and a live `gpt-5.6-luna` call with temperature 0 and `reasoning_effort="none"` returned 200 again.
4. **The call moved back to OpenAI direct,** the only route that gives this model temperature 0. `interpret.py` and its tests went back to exactly the version 2026-09-17 tested, byte for byte.

## What the day added to the 2026-09-17 evaluation

**Temperature 0 does survive a move to OpenRouter — on a different model.** The 2026-09-17 decision was right about `gpt-5.6-luna`, and still is: pinned to first-party OpenAI with `require_parameters: true` and temperature 0, that request 404s today, "No endpoints found that can handle the requested parameters". What the earlier probe didn't test was another model. OpenRouter's catalogue on 2026-09-20 lists 275 models that take both `temperature` and `structured_outputs`, and `openai/gpt-4.1-mini` is the newest OpenAI one among them. **No GPT-5 model takes temperature through OpenRouter,** `gpt-5.4-nano` included.

## Probes, 2026-09-20

Every call sent broken_shop's real redacted labelling payload, with the strict JSON schema built from the real reply contract, temperature 0, and routing pinned. Each reply went through `interpret.py`'s own `_check_reply`, and each run's labels were compared with EXPECTED.md's rows.

| Model, route | Reply check | Labels | Time |
|---|---|---|---|
| **`openai/gpt-4.1-mini`, zero-retention endpoints (the fallback)** | **3 of 3 passed** | **every `category` and `implication` matched the answer key** | **2.6 to 3.9 s** |
| `openai/gpt-4.1-mini`, first-party OpenAI | 3 of 3 passed | the same | 2.6 to 3.5 s |
| `openai/gpt-4.1-nano`, both routes | 3 of 3 passed | `phone` came back `other` in 3 of 3, against the key's `identifier` | 2.1 to 3.2 s |
| `openai/gpt-4o-mini`, both routes | 3 of 3 passed | matched the answer key | 2.4 to 10.3 s |
| `openai/gpt-5.6-luna`, first-party OpenAI, temperature 0 | refused before any provider saw it: 404 | — | — |

`gpt-4.1-nano` is cheaper ($0.10/$0.40 per 1M against $0.40/$1.60) and was rejected on labels alone. `gpt-4o-mini` passed too, and lost to `gpt-4.1-mini` only for being the older model this project moved off on 2026-09-17.

## The route the fallback pins

`"provider": {"zdr": true, "require_parameters": true, "allow_fallbacks": false}`, sent with every request.
- **`zdr`** holds the request to zero-retention endpoints. For `openai/gpt-4.1-mini` those are Azure (`azure`, `azure/swedencentral`), from `GET /api/v1/endpoints/zdr`. Every reply in the live check came from Azure.
- **`require_parameters`** refuses an endpoint that doesn't list `temperature`, instead of letting it drop the parameter silently, which is how OpenRouter lost temperature 0 in the 2026-09-17 probes.
- **`allow_fallbacks: false`** stops a quiet hop to an endpoint neither rule covers. `gpt-4.1-mini` has no Amazon Bedrock endpoint at all, unlike luna, whose Bedrock endpoint supports no structured outputs.
- **The timeout goes to 90 seconds,** from 60. This route answered in 2.6 to 3.9 s, but the 64-second cold start seen on 2026-09-17 is the reason for headroom; a timeout is retried, by which time the endpoint is warm.

## Retention, checked on 2026-09-20

- **The zero-retention route retains nothing,** which is better than the OpenAI-direct profile this project accepted: OpenAI's abuse-monitoring logs keep API payloads for up to 30 days.
- **The account-level prompt-logging opt-in isn't visible from here.** `GET /api/v1/key` returns `label`, `limit`, `usage`, `rate_limit`, `allowed_data_regions` (`["global"]`) and the rest, and nothing about logging or data policy. **Before the fallback is used for real, confirm in OpenRouter's dashboard, under privacy settings, that prompt logging is off.**

## Taking the fallback: what changes

- `interpret.py`: `MODEL = "openai/gpt-4.1-mini"`; `BASE_URL = "https://openrouter.ai/api/v1"` passed to the client; the key read from `SDA_OPENROUTER_T`; no `reasoning_effort` (gpt-4.1-mini has none to turn off, and an unknown parameter fails `require_parameters`); `extra_body={"provider": {...}}` as above; `REQUEST_TIMEOUT_SECONDS = 90.0`; the provider each reply reports logged beside the model.
- The pins that follow it: `test_interpret.py` (model, the absent `reasoning_effort`, the provider block, the base URL, the key's name), `mutate.py`'s interpret group, and the key named in `check_live_labels.py` and `run_scan.py`'s text.
- Nothing else: no contract change, no fixture change, nothing downstream. `preflight/tests/conftest.py` already removes both keys, so tests stay offline either way.

## What would put the call back on OpenRouter

- **The OpenAI project hitting its spend limit again,** or that key being withdrawn.
- **Wanting zero retention**, at the cost of the older model.
- **A GPT-5 model gaining `temperature` on OpenRouter,** which would remove the cost entirely. Today none has it.

---
# The original evaluation, 2026-09-17 (decided against)

**Decided against on 2026-09-17.** Agent 1's one LLM call goes to the OpenAI API directly, with key `OPENAI_API_KEY`. OpenRouter, with key `SDA_OPENROUTER_T`, was evaluated as the route to the same model, `gpt-5.6-luna`, and rejected. The project lead's reasons:
- **Determinism is a requirement, not a nice-to-have: the same repo scanned twice must give the same findings, because neither a founder nor a regulator can act on a report whose evidence changes between runs.** It's the reason Agent 1 isn't a ReAct agent at all. OpenRouter can't pass temperature 0 to this model, and losing it is a direct hit to that principle, not a minor parameter loss.
- **The retention upside is real, but it's conditional.** It depends on an account-level logging setting that can't be verified from inside a session. The project has refused unverified guarantees everywhere else it mattered: the second redaction check on the OpenAI payload, `scan_status` instead of a docstring promise, and `label_basis` as a constant instead of a comment.
- **OpenAI's retention isn't a new risk profile.** The payload is already redacted twice and reduced to structured findings, not raw code. OpenAI's standard abuse-monitoring retention is the same profile the whole pipeline already operates under and has judged acceptable.
- **The latency problem was observed, not hypothetical.** A call through the zero-retention route took 64 seconds, past `interpret.py`'s own 60-second timeout.

This record is kept in case the project's compliance posture ever needs to be stricter than a bootcamp demo requires. Everything below was checked on 2026-09-17.

## 1. The route
- **Slug:** `openai/gpt-5.6-luna`, canonical slug `openai/gpt-5.6-luna-20260709`, from OpenRouter's public `GET /api/v1/models`.
- **Supported parameters,** for the model and for every one of its endpoints: `reasoning`, `include_reasoning`, `seed`, `max_tokens`, `response_format`, `structured_outputs`, `tools`, `tool_choice` and `reasoning_effort`, and on some endpoints `max_completion_tokens`. **`temperature` isn't one of them.** Direct, OpenAI accepts temperature 0 for this model once `reasoning_effort` is `none`.
- **Seven endpoints from three companies,** from `GET /api/v1/models/openai/gpt-5.6-luna/endpoints`:
  - OpenAI: standard, flex and fast tiers.
  - Azure: general, US and EU.
  - Amazon Bedrock: us-east-1. Its endpoint lists neither `response_format` nor `structured_outputs`, so a request that isn't pinned to a provider can land where the strict schema isn't honoured.

## 2. Probe results
Every call sent broken_shop's real redacted labelling payload, with a strict JSON schema built from the real reply contract and `reasoning_effort: "none"`. Each reply went through `interpret.py`'s own reply check. Routing was always pinned, and nothing was sent to Bedrock.

| Route | Temperature 0 | Result |
|---|---|---|
| First-party OpenAI, `require_parameters: true` | sent | Refused before any provider saw it: 404, "No endpoints found that can handle the requested parameters" |
| Zero-retention endpoints (`zdr: true`), `require_parameters: true` | sent | The same refusal |
| Zero-retention endpoints, served by Azure | not sent | 3 of 3 passed the reply check, no reasoning tokens. 64.2 s, then 4.5 s and 3.9 s |
| First-party OpenAI | not sent | 3 of 3 passed, no reasoning tokens |
| First-party OpenAI, `require_parameters: false` | sent | 3 of 3 passed, but temperature 0 wasn't applied: per OpenRouter's docs, providers "will ignore unknown parameters", and nothing in the response says so |
| **OpenAI direct (chosen)** | **sent and accepted** | **3 of 3 passed, no reasoning tokens, 7.5 to 9.0 s** |

The labels were the same across all 12 runs on both routes. `category` came back `identifier` three times and `sensitive_identifier` once, matching EXPECTED.md. `data_leaves_country` came back `unknown` for mixpanel and `likely` for boto3.

## 3. Retention
- **OpenRouter itself:**
  - Its FAQ says: "We do zero logging of your prompts/completions, even if an error occurs, unless you opt-in to logging them".
  - It logs "basic request metadata (timestamps, model used, token counts)".
  - The opt-in lets users "log their prompts and completions in exchange for a 1% discount on usage costs".
  - Its privacy policy says: "OpenRouter does not use your Inputs or Outputs for model training".
  - **Not verified:** whether this account has opted in. The setting lives in OpenRouter's privacy settings page, which the API doesn't expose.
- **Zero Data Retention (ZDR) on OpenRouter:**
  - It's requested per call with `"provider": { "zdr": true }`, and the live list is at `GET /api/v1/endpoints/zdr`.
  - For `gpt-5.6-luna`, only the Azure endpoints (general, US, EU) are listed.
  - Its ZDR docs say enforcing it "Removes first-party OpenAI endpoints (Azure remains available)".
  - In-memory caching isn't counted as retention. Some providers "do not train on your data but *do* retain it (e.g. to scan for abuse or for legal reasons)".
- **OpenAI's API,** whether direct or first-party through OpenRouter:
  - "data sent to the OpenAI API is not used to train or improve OpenAI models (unless you explicitly opt in to share data with us)".
  - "abuse monitoring logs are generated for all API feature usage and retained for up to 30 days, unless longer retention is required by law".
  - Zero Data Retention is "subject to prior approval by OpenAI".
- **Provider routing controls** from OpenRouter's docs: `order`, `only`, `ignore`, `allow_fallbacks`, `require_parameters`, `data_collection` (`"allow"` or `"deny"`) and `zdr`. With `require_parameters` false, providers "will ignore unknown parameters". With it true, "the request won't even be routed to that provider".

## 4. What revisiting would take
- **Temperature:** a route whose endpoints list `temperature` for the chosen model, or a decision to drop temperature 0 from C1, which undoes the determinism argument above.
- **Retention:** confirm in the OpenRouter account's privacy settings that prompt logging is off, then pin every request with `"provider": {"zdr": true, "require_parameters": true, "allow_fallbacks": false}`.
- **Latency:** measure the zero-retention route against `interpret.py`'s 60-second timeout before relying on it.
- **Key:** OpenRouter's key lives in `SDA_OPENROUTER_T`, a non-standard name, not `OPENROUTER_API_KEY`.

Sources, read on 2026-09-17:
- OpenRouter's API: `openrouter.ai/api/v1/models`, `.../models/openai/gpt-5.6-luna/endpoints` and `.../endpoints/zdr`.
- OpenRouter's docs: `openrouter.ai/docs/features/privacy-and-logging`, `/docs/features/zdr`, `/docs/features/provider-routing` and `/docs/faq`.
- OpenRouter's privacy policy: `openrouter.ai/privacy`.
- OpenAI's data guide: `developers.openai.com/api/docs/guides/your-data`.

The probes were throwaway scripts and aren't kept.
