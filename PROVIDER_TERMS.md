# Provider Terms, Credentials and Identifier Mapping

**Component:** P1 real-provider integration (`OpenCodeAdapter`, first-party
`AnthropicAdapter` / `GeminiAdapter` / `OpenAIAdapter`, `CircuitBreaker`,
`ProviderGateway`, `backend/tests/test_real_inference.py`,
`backend/tests/test_providers2.py`).
**Verification date:** 2026-12-08 (official pages fetched/read on this date).
**Legal notice:** This is an engineering record of what the official text says, not legal advice.
Anything labelled `UNVERIFIED` must be confirmed with the provider in writing before reliance.

In this document **CUF** means *customer-facing use / commercial orchestration where a third party
(your customer or tenant) receives the benefit of inference through your platform*, including
multi-tenant SaaS, service-bureau/timesharing arrangements, and passing an API key or credits
through to others. It does **not** mean merely using the API for your own organization's internal
workloads.

## 1. Official sources checked

| Source (exact URL) | What was verified | Status |
| --- | --- | --- |
| https://opencode.ai/legal/terms-of-service | Terms of Use, effective **2026-11-25**: internal-use-only rule, use restrictions, IP ownership, third-party models, billing, arbitration | VERIFIED (page fetched 2026-12-08) |
| https://opencode.ai/docs/console/api/inference?format=md | Chat Completions / Responses / Messages endpoints, auth, free-tier 403 rule, `usage.cost` / `usage.opencode` fields | VERIFIED (page fetched 2026-12-08) |
| https://opencode.ai/docs/console/api/models?format=md | `/inference/v1/models` OpenAI-shaped list; `limit.context`, `limit.output`, `capabilities`, `cost.text.*`, `api` protocol map | VERIFIED (page fetched 2026-12-08) |
| https://opencode.ai/docs/console/models | CLI selection format `opencode/<model-id>` vs bare API model id | VERIFIED via official docs search result 2026-12-08 |
| https://opencode.ai/legal | Legal index: Terms effective 2026-11-25, Privacy effective 2026-12-01, Refund effective 2026-11-25; open-source MIT license | VERIFIED via official index 2026-12-08 |
| https://opencode.ai/console/legal/opencode-customer-agreement.pdf | Enterprise customer agreement: internal-business-purpose grant, timesharing/service-bureau and resale restrictions, competing-model restriction | PARTIAL: search-index excerpt only; **UNVERIFIED** in full — read the PDF and confirm with counsel before signing |
| https://opencode.ai/console/enterprise | Channel for written approval, security review, volume pricing, contracts | VERIFIED via official page 2026-12-08 |
| https://www.anthropic.com/legal/commercial-terms | Commercial Terms of Service, effective **2025-06-17**: govern API keys; §A.1 permits powering products/services for Customer's own customers/end users; §B no training on Customer Content; §D.4 competing-product/resale restriction; §H fees | VERIFIED (page fetched 2026-12-08) |
| https://www.anthropic.com/legal/consumer-terms | Consumer Terms, effective **2025-10-08**, apply to individuals; expressly state they do **not** govern API keys / Anthropic Console (Commercial Terms do) | VERIFIED (page fetched 2026-12-08) |
| https://platform.claude.com/docs/en/api/messages | `POST /v1/messages` shape: top-level `system`, `messages`, `tools[].input_schema`, `tool_use`/`tool_result` blocks, `stream`, `usage.input_tokens` / `output_tokens` | VERIFIED (page fetched 2026-12-08) |
| https://ai.google.dev/gemini-api/terms | Gemini API Additional Terms, effective **2026-03-23**: professional/business purpose, making API Clients available to users, EEA/CH/UK paid-only rule, safety-feature rules, paid vs unpaid data use, 18+ | VERIFIED (page fetched 2026-12-08) |
| https://ai.google.dev/api/generate-content | `generateContent` / `streamGenerateContent`, `systemInstruction`, `functionCall`/`functionResponse`, `promptFeedback.blockReason`, `finishReason`, `usageMetadata` field names | VERIFIED (page fetched 2026-12-08) |
| https://openai.com/policies/business-terms/ | OpenAI Services Agreement, effective **2026-01-01**: §2.2 API integration into Customer Applications made available to End Users, §3.1/3.3 key-sharing and resale restrictions, §4.1/4.2 Output ownership and no training by default | VERIFIED (page fetched 2026-12-08) |
| https://openrouter.ai/terms | OpenRouter Terms of Service, last updated **2026-08-31**: §5.1 covers "you, your Authorized Users, and your customers" using Models, §5.2 Model-Term flow-down, §7(4)/(14) no resale/transfer of API access | VERIFIED (page fetched 2026-12-08) |
| https://openrouter.ai/docs/quickstart | OpenRouter endpoint conventions: `https://openrouter.ai/api/v1` as an OpenAI-SDK-compatible base URL; Responses API also offered; optional attribution headers | VERIFIED (page fetched 2026-12-08) |

Network note: harness `webfetch` was available and returned the official pages listed above on
2026-12-08. The OpenCode terms pages were fetched earlier the same day by this workstream and are
re-checked for consistency here (not re-fetched in this pass). No inference key was present in the
environment, so **no live inference was attempted and no money was spent**.

Documents *referenced by* the fetched terms but not fetched/verified here are explicitly
`UNVERIFIED` in full, including:
https://developers.google.com/terms, https://policies.google.com/terms/generative-ai/use-policy,
https://cloud.google.com/terms, https://www.anthropic.com/legal/data-processing-addendum,
https://www.anthropic.com/legal/service-specific-terms, https://openai.com/policies/usage-policies/,
https://openai.com/policies/service-terms/, https://openrouter.ai/docs/features/provider-routing#terms-of-service.

## 2. What the official terms permit (as written, 2026-12-08)

| Intended use | Status | Exact evidence / why |
| --- | --- | --- |
| Internal commercial use by the account holder (pay-as-you-go API from your own backend, for your own organization) | **PERMITTED as written** | ToS: “You will only use the Services for your own internal use, and not on behalf of or for the benefit of any third party”; “you (a) retain your ownership rights in Input and (b) own the Output. We hereby assign to you all our right, title, and interest, if any, in and to Output.” Paid Services/Billing sections permit paid use. |
| Owning and using generated Output in your own product | **PERMITTED as written** | Same “Your IP” assignment. Output may be similar to other users' output; no exclusivity promised. |
| **CUF / multi-tenant orchestration for your customers** | **NOT PERMITTED under the standard ToS without written approval** | ToS use restriction 14: cannot “resells, sublicenses, or otherwise makes the Services, or any account, API key, credentials, or Credits, available to any third party, except as expressly approved by OpenCode in writing”; combined with the internal-use-only sentence above. Enterprise agreement excerpt (§2(c)(i)-(ii)) also bars “timesharing or service bureau purposes” and “any purpose other than for the internal benefit of Customer”. |
| Letting tenants use your OpenCode key/credits or reselling inference capacity | **NOT PERMITTED** | ToS restriction 14; “Credits may not be sold, transferred, or shared.” |
| Unattended/background agent dispatch (our worker runs without a logged-in user) | **UNVERIFIED** | ToS restrictions 5 (“automatically or programmatically extracts data or Output”) and 10 (“processes that run or are activated while you are not logged into the Services”). A service-account key exists, but whether automated multi-agent orchestration is within the permitted internal use must be confirmed in writing. |
| Using Output to train or improve competing models | **NOT PERMITTED** | ToS restriction 7; enterprise agreement excerpt §2(c)(vi). |
| Free-tier chat models from a non-OpenCode client | **TECHNICALLY BLOCKED** | Inference API docs: “Free-tier chat models are only available from within OpenCode; other clients receive HTTP 403, even with an API key. Use paid models or a Go subscription from other clients.” This is a product restriction, not a ToS grant. |
| Data retention / training on prompts | **PARTLY VERIFIED** | ToS: paid accounts' Content is not used to develop/improve the Services; unpaid accounts may be, except Connected Service content; Third Party Model providers' own retention policies still apply. Per-model training/retention flags: `UNVERIFIED` until measured from `/models` and confirmed with OpenCode. |
| A negotiated enterprise addendum that allows CUF | **UNVERIFIED** | Check https://opencode.ai/console/legal/opencode-customer-agreement.pdf and https://opencode.ai/console/enterprise; obtain written approval (help@anoma.ly) before enabling customer-facing orchestration. |

**Engineering consequence:** the OpenCode default posture is internal-use-only. Before exposing
OpenCode-backed inference to external customers/tenants, legal approval from OpenCode is required;
this code does not implement or encourage key sharing, resale, or sublicensing. The adapter uses
the documented `POST /inference/openai/v1/chat/completions` and `GET /inference/v1/models`
endpoints only.

### 2A. New adapters — commercial stance on third-party orchestration

| Provider | Source (exact URL) | What the official text says (cited) | Stance / status |
| --- | --- | --- | --- |
| **Anthropic (API)** | https://www.anthropic.com/legal/commercial-terms; https://www.anthropic.com/legal/consumer-terms | Commercial Terms §A.1: “Subject to these Terms, Anthropic gives Customer permission to use the Services, including to power products and services Customer makes available to its own customers and end users (“Users”).” Consumer Terms explicitly say they do not govern API keys/Console. §B: “Anthropic may not train models on Customer Content from Services.” §D.4: no competing product or “resell the Services except as expressly approved by Anthropic”. | **CUF PERMITTED as written** for API-based products/end users under Commercial Terms, with the competing-product/resale restrictions. The consumer terms do **not** apply to API keys. Whether reselling raw capacity needs written approval is answered by §D.4 (yes). VERIFIED 2026-12-08. |
| **Google Gemini API** | https://ai.google.dev/gemini-api/terms | “Use of Google AI Studio and Gemini API is for developers building with Google AI models for professional or business purposes, not for consumer use”; “You may only access the Services (or make API Clients available to users) within an available region”; “You may use only Paid Services when making API Clients available to users in the European Economic Area, Switzerland, or the United Kingdom.” Safety features must not be bypassed; user is responsible for safety settings. Unpaid quota prompts/responses may be used to improve Google products; paid quota prompts/responses are not (limited safety logging). | **CUF PERMITTED as written for API Clients** (the text expressly contemplates making API Clients available to users), subject to region + paid-only rules in EEA/CH/UK and flow-down of the Prohibited Use Policy. **UNVERIFIED**: whether specific service-bureau/resale arrangements require separate Google approval — the fetched text does not say; confirm in writing. VERIFIED text 2026-12-08. |
| **OpenAI (API)** | https://openai.com/policies/business-terms/ | Services Agreement §2.2: “This includes the right to use OpenAI’s API to integrate the Services into Customer Applications and to make Customer Applications available to End Users.” §17 defines End Users to include customers, agents, consultants, etc. §3.1: “Customer may not resell or lease access to its Account or any End User Account.” §3.3(g): no buying/selling/transferring API keys. §4.1 Customer owns Output; §4.2 “OpenAI will not use Customer Content to develop or improve the Services, unless Customer explicitly agrees.” | **CUF PERMITTED as written** via Customer Applications made available to End Users (customers included), with no raw key sharing/resale and the §3.3 competing-model restriction. VERIFIED 2026-12-08. Consumer Terms (https://openai.com/policies/terms-of-use/) not fetched: **UNVERIFIED** for consumer products. |
| **OpenRouter (aggregator profile)** | https://openrouter.ai/terms; https://openrouter.ai/docs/quickstart | Terms §5.1 explicitly covers “you, your Authorized Users, and your customers (to the extent you incorporate the Service into your own products and services)” and requires reviewing each Model's terms; §5.2 requires flow-down to those users/customers; §7(4) forbids “reselling API access to Models or otherwise developing a competing service”; §7(14) forbids selling/transferring access. | **CUF CONTEMPLATED/PERMITTED as written with flow-down duties**, not raw resale of API access. Per-model terms at https://openrouter.ai/docs/features/provider-routing#terms-of-service are **UNVERIFIED** (not fetched; must be checked model by model). VERIFIED OpenRouter terms 2026-12-08. |
| **Local / self-hosted models** | N/A (operator-owned) | No third-party service terms apply to a model you run yourself; your own infrastructure, model license, and data policy govern. | **NOT APPLICABLE** to third-party provider terms. The adapter only requires a reachable OpenAI-compatible endpoint. |

**Default posture:** internal-use and customer-facing integration through each provider's documented
API are supported as written by the cited text. Passing raw keys/credits to tenants or reselling
raw inference capacity is not implemented. Before enabling any CUF deployment, the operator must
review the current terms and the `UNVERIFIED` items above.

## 3. BLOCKER (environment, 2026-12-08)

**Current blocker:** no inference credential is present in this environment — checked by *presence
only*, values were never printed or logged: `OPENCODE_API_KEY`, `ANTHROPIC_API_KEY`,
`GEMINI_API_KEY`, `GOOGLE_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` all absent.
Consequences:

* All seven `@pytest.mark.real` tests in `backend/tests/test_real_inference.py` skip with the exact
  BLOCKER reason. Zero live HTTP calls were made; measured spend is **$0.00**.
* No `/models` capabilities were measured, so §4 is entirely `UNKNOWN`.
* The mock-path tests (7 in `test_real_inference.py`, 23 in `test_providers2.py`) passed and prove
  config parsing, redaction, translation, capability mapping, budget capping, circuit breaking,
  5xx fallback and usage recording **without** real inference. Mock output is flagged
  `is_mock=True` and is never presented as real.

**Who provides what:**

| Item | Provider / source | Notes |
| --- | --- | --- |
| `OPENCODE_API_KEY` | OpenCode account owner or workspace admin, https://opencode.ai/console → personal API key or service-account key | Service account needs **Models › Read** to call `/inference/v1/models`. Use a paid model or a Go subscription; free-tier chat models return 403 to non-OpenCode clients. |
| `OPENCODE_BASE_URL` | Operator config; default `https://api.opencode.example` (env example) / documented `https://opencode.ai/inference/openai/v1` | Must be the version base, not the full `/chat/completions` URL (a pasted full endpoint is normalized by the adapter). |
| `OPENCODE_TIMEOUT_S` | Operator config; default `30.0` | Validated positive, max 600. |
| `OPENCODE_MAX_BUDGET_USD` | Operator config; default `0.50` | Hard per-adapter spend cap; test module never exceeds three calls or 256 `max_tokens`. |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_BASE_URL` | Anthropic account owner, https://console.anthropic.com/ | Adapter sends `x-api-key` + `anthropic-version` to `POST /v1/messages`; no model or price is hard-coded. |
| `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | Google AI Studio / Cloud project owner, https://aistudio.google.com | Adapter sends `x-goog-api-key`; use Paid Services for CUF in EEA/CH/UK per the Additional Terms. |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` | OpenAI account owner, https://platform.openai.com/ | Adapter uses Chat Completions at `https://api.openai.com/v1` by default. |
| `OPENROUTER_API_KEY` | OpenRouter account owner, https://openrouter.ai/ | Used only by the OpenAI-compatible profile in §8; per-model terms must be reviewed. |
| Written CUF approval (only where required) | Provider legal/enterprise channels | OpenCode ToS restriction 14 requires it; Anthropic/OpenAI/Gemini/OpenRouter cited text permits documented API integration into customer-facing applications, subject to the restrictions in §2A. |

**What gets unblocked when a key exists:** the seven live tests run (1 `GET /models` + 2 chat
completions, ≤256 `max_tokens` each, ≤$0.50 total), actual capabilities and costs are measured,
and §4 can be filled with observed values only.

Commands (from repository root, after exporting the key):

```powershell
python -m pytest backend/tests/test_real_inference.py -q -rs
python backend/tests/test_real_inference.py   # built-in smoke runner; -m real only
```

## 4. Model identifier mapping — **UNKNOWN until measured**

The official docs distinguish two identifier spaces: the **wire/API id** (bare id used in
`POST /chat/completions`, e.g. as the `model` field) and the **CLI selection string**
(`opencode/<model-id>` in `opencode.json`). They are **not assumed equal**. Our adapter stores both
as nullable fields (`api_id`, `cli_alias`); `cli_alias` stays `None` unless the `/models` entry
explicitly advertises one. Documentation examples are deliberately **not** copied into this table:
no value below is claimed as measured.

| Row to measure (first observed entry of this kind) | Registry key in this platform | API id (wire) | CLI alias | API family / endpoint | Context window | Max output | Tools | Streaming | Vision | Price in / out per 1M USD | Measured cost per call | Verified at |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `/models` entry #1 (chat) | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| `/models` entry #2 (chat) | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| First tools-capable entry, if any | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| First model used for structured JSON | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| First model used for the coding task | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |

Mapping rules implemented (all measured-only; `None` means unknown, never invented):

| Registry / contract field | Source field in `/inference/v1/models` entry |
| --- | --- |
| `api_id` and `id` | `id` (or explicit `model_id`); never derived from the CLI alias |
| `cli_alias` | explicit `cli_alias` / `cli_id` / `cli_model` / `opencode_model` / `aliases.cli`; otherwise `None` |
| `name` | `name`; otherwise `None` (registry row falls back to `api_id`) |
| `context_window` | `limit.context` (fallback `context_window`) |
| `max_output_tokens` | `limit.output` (fallback `max_output_tokens`) |
| `supports_tools` | `capabilities.tools.supported` |
| `supports_streaming` | explicit `supports_streaming` / `streaming_supported` only; `None` if absent |
| `supports_vision` | `modalities.input` containing an `image/...` entry; `None` if `modalities` absent |
| `capabilities` | keys whose `supported` is `true`, plus the factual `type` (e.g. `chat`); unsupported keys omitted |
| `pricing` (USD per 1M tokens) | `cost.text.input.price`, `cost.text.output.price`, `cost.text.input.cache.read`, `cost.text.input.cache.write` |
| `protocols` | keys of `api` (e.g. `chat-completions`, `responses`) |

Newly discovered rows are always `verified=False`, `enabled=False`, `source="discovery"`; a live
ping is required before any routing eligibility. `api_id`/`cli_alias` are returned in
`DiscoveredCapability.to_registry_fields()` and in `ProviderModel.raw`; persisting them as first-class
columns is the registry/schema owner's decision (no column is assumed).

## 5. Spend and call caps (enforced in code)

* `OPENCODE_MAX_BUDGET_USD` defaults to **0.50**; `OpenCodeAdapter.chat()` fails fast with
  `ProviderBudgetError` once the reported `usage.cost` has reached the cap.
* The test module reserves at most **3** live HTTP calls: one `/models` discovery, one text/coding
  completion, one structured-JSON completion. Additional live tests reuse those measured responses.
* Every live chat request sets `max_tokens <= 256`; the adapter also applies a hard `max_tokens_cap`
  of 256 by default.
* HTTP 5xx/timeout/connection failures fall back to `MockProvider`; fallback responses carry
  `is_mock=True`, are recorded as mock usage, and are never reported as real inference.
* Report after a key is supplied: actual call count, actual `usage.cost` totals, and the filled
  table above. Until then: **calls 0, spend $0.00, all identifiers UNKNOWN.**

## 6. Provider-independent adapters (P1)

| Adapter | Wire protocol | Credential source | What is *not* hard-coded |
| --- | --- | --- | --- |
| `AnthropicAdapter` | `POST /v1/messages`, SSE stream events | constructor `api_key` or `ANTHROPIC_API_KEY` | models, prices, capabilities |
| `GeminiAdapter` | `POST /v1beta/models/{model}:generateContent` / `:streamGenerateContent?alt=sse` | constructor `api_key` or `GEMINI_API_KEY` / `GOOGLE_API_KEY` | models, prices, safety thresholds |
| `OpenAIAdapter` | `POST /v1/chat/completions` (not Responses — see module docstring) | constructor `api_key` or `OPENAI_API_KEY` | models, prices |
| `OpenCodeAdapter`, `OpenAICompatibleAdapter` | OpenAI-compatible chat + `/models` | constructor / env / encrypted config | models, prices |

Translation and normalization implemented:

* Anthropic: `system` extraction, tool definition `input_schema`, `tool_use` ↔ `tool_result`
  mapping, SSE `message_start` / `content_block_delta` / `message_delta` accumulation,
  `input_tokens` / `output_tokens` / `cache_read_input_tokens` usage, 429/5xx/408/504/timeout →
  `ProviderError` family.
* Gemini: `systemInstruction`, `functionDeclarations` ↔ `functionCall`/`functionResponse`,
  `usageMetadata` token mapping, and safety blocks (`promptFeedback.blockReason`,
  `finishReason=SAFETY|...`, `safetyRatings[].blocked`) → `ProviderContentFilteredError`.
* No adapter logs a key: keys only appear in request headers, `repr()` uses `redact()`, and HTTP
  error messages contain status / sanitized error type only.

Gateway reliability (per-provider, not global):

* `CircuitBreaker`: `closed` → `open` after **5 consecutive failures**, `cooldown_s=60`, then one
  `half_open` success probe; failure reopens with a fresh cooldown. Clock is injectable for tests.
* `HealthRecord`: `last_ok`, `consecutive_failures`, `avg_latency_ms` (plus `opened_at`, sample
  count and probe flag) is kept per provider id.
* `ProviderGateway.chat` skips open circuits, records success/failure outcomes, preserves the
  configured fallback chain, and does **not** fall back on 4xx client errors.
* A provider whose type requires a credential is registered **disabled** when no key can be
  resolved, with an explicit `disabled_reason` (no secret value). Injected adapters are trusted to
  hold their own credentials; mock providers require none.

## 7. REAL vs MOCK test evidence (2026-12-08)

| Test module / marker | Mode | Count | Result | Network | Spend |
| --- | --- | --- | --- | --- | --- |
| `test_providers2.py` (`@pytest.mark.mock`) | MOCK | 23 | PASS | none (httpx `MockTransport`) | $0.00 |
| `test_real_inference.py` (`@pytest.mark.mock`) | MOCK | 7 | PASS | none | $0.00 |
| `test_providers.py` | MOCK (API/DB only) | 1 | PASS | none | $0.00 |
| `test_real_inference.py` (`@pytest.mark.real`) | REAL | 7 | SKIP (no key) | none | $0.00 |

Command run: `python -m pytest tests/test_providers2.py tests/test_providers.py tests/test_real_inference.py -q -rs`
→ **31 passed, 7 skipped**. No live API calls were made; real spend **$0.00**.

## 8. OpenRouter / local configuration profiles (no code duplication)

Both are `type: openai-compatible` / `openai_compatible` profiles of `OpenAICompatibleAdapter`;
no new adapter class is needed. Keys are supplied via `api_key_env` (recommended) or a ciphertext
decrypted by the gateway's `decrypt_fn` — never hard-coded.

```python
# OpenRouter profile (docs: https://openrouter.ai/docs/quickstart)
config = {
    "provider_id": "openrouter",
    "type": "openai-compatible",
    "base_url": "https://openrouter.ai/api/v1",
    "api_key_env": "OPENROUTER_API_KEY",
    "options": {"timeout": 30.0, "max_retries": 3},
}
# Local / self-hosted OpenAI-compatible server (e.g. localhost:11434)
config = {
    "provider_id": "local",
    "type": "openai_compatible",
    "base_url": "http://127.0.0.1:11434/v1",
    "api_key_env": "LOCAL_API_KEY",  # omit the key entirely if the server needs none
    "options": {"allow_private_hosts": True, "timeout": 30.0},
}
```

`validate_base_url()` rejects embedded credentials and non-http(s) schemes; pass
`allowed_hosts` / `allow_private_hosts=False` for untrusted configurations. With no resolvable
credential the gateway registers the profile as disabled with an explicit reason (§6), so it is
never silently called anonymously. **UNVERIFIED**: OpenRouter documents both the Responses API
and an OpenAI-SDK-compatible `https://openrouter.ai/api/v1` base URL; availability of
`/chat/completions` for every catalog model should be confirmed against
https://openrouter.ai/docs/quickstart and https://openrouter.ai/docs/api_reference before production use.
