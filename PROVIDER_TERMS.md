# Provider Terms, Credentials and Identifier Mapping

**Component:** P1 real-provider integration (`OpenCodeAdapter`, `ProviderGateway.from_env`,
`backend/tests/test_real_inference.py`).
**Verification date:** 2026-12-08 (official pages fetched/read on this date).
**Legal notice:** This is an engineering record of what the official text says, not legal advice.
Anything labelled `UNVERIFIED` must be confirmed with OpenCode in writing before reliance.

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

Network note: this environment has **no `SEARCH_API_KEY`**, but the harness web-search/fetch tools
were available and returned the official pages above. No inference key was present, so no live
inference was attempted and no money was spent.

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

**Engineering consequence:** the platform's default posture is internal-use-only. Before exposing
OpenCode-backed inference to external customers/tenants, legal approval from OpenCode is required;
this code does not implement or encourage key sharing, resale, or sublicensing. The adapter uses
the documented `POST /inference/openai/v1/chat/completions` and `GET /inference/v1/models`
endpoints only.

## 3. BLOCKER (environment, 2026-12-08)

**Current blocker:** `OPENCODE_API_KEY` is absent in this environment (presence checked; the value
was never printed or logged). `SEARCH_API_KEY` is also absent, though official-page fetching still
worked via the harness tools. Consequences:

* All seven `@pytest.mark.real` tests in `backend/tests/test_real_inference.py` skip with the exact
  BLOCKER reason. Zero live HTTP calls were made; measured spend is **$0.00**.
* No `/models` capabilities were measured, so §4 is entirely `UNKNOWN`.
* The mock-path tests (7) passed and prove config parsing, redaction, capability mapping, budget
  capping, 5xx fallback and usage recording **without** real inference. Mock output is flagged
  `is_mock=True` and is never presented as real.

**Who provides what:**

| Item | Provider / source | Notes |
| --- | --- | --- |
| `OPENCODE_API_KEY` | OpenCode account owner or workspace admin, https://opencode.ai/console → personal API key or service-account key | Service account needs **Models › Read** to call `/inference/v1/models`. Use a paid model or a Go subscription; free-tier chat models return 403 to non-OpenCode clients. |
| `OPENCODE_BASE_URL` | Operator config; default `https://opencode.ai/inference/openai/v1` | Must be the version base, not the full `/chat/completions` URL (a pasted full endpoint is normalized by the adapter). |
| `OPENCODE_TIMEOUT_S` | Operator config; default `30.0` | Validated positive, max 600. |
| `OPENCODE_MAX_BUDGET_USD` | Operator config; default `0.50` | Hard per-adapter spend cap; test module never exceeds three calls or 256 `max_tokens`. |
| Written CUF approval (only if customer-facing use is planned) | OpenCode, https://opencode.ai/console/enterprise or help@anoma.ly | Required by ToS restriction 14; not satisfied by having a key. |

**What gets unblocked when the key exists:** the seven live tests run (1 `GET /models` + 2 chat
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
