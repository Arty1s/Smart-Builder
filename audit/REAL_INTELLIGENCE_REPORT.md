# Real Intelligence Activation — Report (2026-12-11)

Baseline `1230bc7` → this pass. Evidence below is measured, not projected.

## Credential investigation (mandatory item 1)
Checked every supported mechanism and found **no authorized inference credential**:
`OPENCODE_API_KEY`/`OPENAI_API_KEY`/`ANTHROPIC_API_KEY`/`GEMINI_API_KEY`/`OPENROUTER_API_KEY`/`DEEPSEEK_API_KEY` all unset; no `auth.json` at `~/.local/share/opencode`, `~/.config/opencode`, `%APPDATA%\opencode`, `~/.opencode`. OpenCode holds credentials in its app keyring; scraping it or proxying the agent session would violate provider terms, so it was not done.
**Unblock:** `opencode auth login` then `export OPENCODE_API_KEY=...` and `cd backend && python scripts/activate_provider.py --discover` (see `PROVIDER_ACTIVATION.md`).

## Implemented this pass (with evidence)
1. **Semantic retrieval** — `EMBEDDINGS_PROVIDER=local|openai|hash`.
   - `local-lsa-v1` (numpy SVD over TF-IDF with stemming + synonym canonicalisation), explicit `hashv1` fallback now opt-in only.
   - **Measured**: precision@5 0.200 / recall@5 **1.000** / MRR **0.950** on 10 labelled pairs incl. "money back" → refund policy, "ship code" → deploys. `hashv1` scores recall 0.800 / MRR 0.645 — evidence LSA adds real value.
   - Reindex tooling (`scripts/reindex_memory.py`), version-exclusion, migration `0009` (pgvector column when available, `embedding_provider` always), retrieval eval script.
2. **Real deliverables** — multi-file static site generator producing `index.html`, `styles.css`, `app.js`, `README.md`, `tests/test_site.py`, `assets/`; zip with sha256 manifest; sandboxed test execution (`6 passed in 0.08s` measured); HTML escaping verified with an XSS payload; preview endpoint with strict CSP. Live smoke: `POST /deliverables/site` → 200 with 6 files.
3. **Substantive verification** — real URL reachability (SSRF-guarded, cached, 8-URL budget), citation extraction + fabricated-reference heuristics, software build/test execution, numeric recomputation, writing requirement checks. VERIFIED now requires genuinely substantive evidence; offline research returns UNVERIFIED instead of passing.
4. **Platform completion** — WebSocket event stream for `/api/v1` executions, OTLP/HTTP export (env-gated, redacting), SMTP email transport (env-gated), secure admin bootstrap, activation script with budget guard.
5. **Acceptance harness** — `scripts/acceptance.py` runs A–H through the real pipeline and writes a labelled report.

## Acceptance results (this environment)
| Scenario | Status | Cost | Provider |
|---|---|---|---|
| A simple writing | COMPLETED | $0 | MOCK |
| B website | COMPLETED | $0 | MOCK |
| C research | COMPLETED | $0 | MOCK |
| D marketing | COMPLETED | $0 | MOCK |
| E project memory | **PASS** (semantic hit via terminology variance) | $0 | n/a |
| F provider failure | PASS (bounded terminal path) | $0 | MOCK |
| G multi-model | COMPLETED | $0 | MOCK |
| H comparative | COMPLETED | $0 | MOCK |

`acceptance_report.json` verdict: **MOCK-ONLY — real inference blocked by missing credential**. Scenario E is genuinely real (retrieval maths, no inference needed).

## Test evidence
- Backend: **493 passed, 7 skipped, 2 xfailed** (skips = key-gated live inference).
- Frontend: 33 vitest passed; Playwright **6/6**.
- Migrations: 0001→**0009** verified on scratch SQLite; live dev DB healed to 0009.
- New suites: embeddings 19, deliverables 30, verification 38, platform 15.

## Still blocked (exact)
- Real inference, real benchmarks, cost-sustainability report, scenarios A–D/G/H: **credential**.
- PostgreSQL/pgvector/Redis/S3 concrete verification: **Docker daemon unavailable**; code paths + guarded migration exist, pgvector column activates automatically on a capable Postgres.
- OAuth: not implemented (needs provider client credentials); integration points documented in `docs/OAUTH_AND_WS.md`.
- Live payments: not activated (unapproved).

## Status vocabulary (per contract)
- Implemented: embeddings providers, deliverables, verification, WS, OTLP, SMTP, admin bootstrap, acceptance harness.
- Mock-tested: full acceptance sweep, orchestration modes, billing lifecycle.
- Integration-tested: deliverables + artifacts + sandbox, context/RAG, external API.
- Real-provider verified: **none** (blocked).
- Production-infrastructure verified: **none** (Docker blocked).
