# Real Intelligence Activation — Contract (2026-12-11)

Baseline `1230bc7`.

## Blocker (verified, not assumed)
- No `OPENCODE_API_KEY`/provider key in env; no `auth.json` in any documented location (`~/.local/share/opencode`, `~/.config/opencode`, `%APPDATA%\opencode`, `~/.opencode`).
- OpenCode runs as an app holding credentials in its keyring. Scraping that or proxying the local agent session would violate provider terms; NOT done.
- Owner action (exact): `opencode auth login` (or `export OPENCODE_API_KEY=...`) then `cd backend && python scripts/activate_provider.py --discover`.

## This pass builds (all testable without keys)
1. **Embedding providers**: `EMBEDDINGS_PROVIDER=hash|local|openai`.
   - `local`: genuine latent-semantic (LSA/SVD over corpus TF-IDF, numpy) + stemming + synonym normalization. Not neural; labeled "local-lsa".
   - `openai`: real `/v1/embeddings` via existing provider gateway config.
   - pgvector migration 0009 (vector column only when extension available; graceful JSON fallback), embedding_version, reindex on version change, retrieval-quality eval script.
2. **Deliverables**: real multi-file generation (static site: index.html/styles.css/app.js + README + tests), zip artifact, sandboxed build/test execution via existing sandbox runner, file listing/preview endpoints. No "described but not produced" artifacts.
3. **Verification depth**: real HTTP source existence (SSRF-guarded, cached, capped), software build/test execution, fabricated-citation detection, numeric recompute; VERIFIED only with substantive evidence.
4. **API/infra**: WebSocket `/api/v1/executions/{id}/events`, OTLP HTTP export (env-gated), SMTP email transport (env-gated), secure admin bootstrap (`scripts/bootstrap_admin.py`), strict prod config.
5. **Cost guards**: per-execution cap, monthly cap, concurrency limit, pre-estimate, cancellation accounting tests.
6. **Activation tooling**: `scripts/activate_provider.py` (discover→register→verify→benchmark gate), `scripts/acceptance.py` (A–H; labels MOCK vs REAL; refuses to claim real without key).

## Rules
- Never fabricate: unknown prices/capabilities stay null; MOCK results labeled.
- No new heavy deps without need. numpy allowed; pgvector optional import.
- Preserve 391 backend / 33 frontend / 6 E2E tests.
- Migration chain: 0008 → **0009** (single new revision).
- Do not edit `backend/app/main.py` (coordinator wires).
