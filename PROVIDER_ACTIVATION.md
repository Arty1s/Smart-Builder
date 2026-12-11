# Provider Activation (exact steps)

Real inference is the only remaining blocker for real benchmarks and acceptance
scenarios A–D, G, H. Skept is wired for it; it just needs an authorized credential.

## 1. Provide a credential (pick ONE)

```bash
# Option A — OpenCode (recommended, matches the runtime)
opencode auth login                    # stores credentials in OpenCode's keyring
# then export the key the app should use:
export OPENCODE_API_KEY="<your key>"   # PowerShell: $env:OPENCODE_API_KEY="..."
export OPENCODE_BASE_URL="https://<your inference base>/v1"

# Option B — any OpenAI-compatible provider
export OPENAI_API_KEY="..."
export OPENAI_BASE_URL="https://api.openai.com/v1"
```

The app never invents credentials; with none set it uses `MockProvider` and
labels every result as MOCK (never as real inference).

## 2. Discover + register models

```bash
cd backend
python scripts/activate_provider.py --discover          # lists models (no secrets printed)
python scripts/activate_provider.py --register --models <id1>,<id2>
python scripts/activate_provider.py --test <model-id>    # 16-token smoke, prints usage + cost
```

Budget guard: `ACTIVATE_MAX_USD` (default 0.05) caps activation spend.

## 3. Run the real acceptance sweep

```bash
python scripts/acceptance.py --real
cat scripts/acceptance_report.json
```

`--real` refuses to report success when no credential is present; results are
labelled REAL vs MOCK.

## 4. Benchmarks (real measurements)

```bash
python -c "from app.services.benchmarks import BenchmarkEngine; print(BenchmarkEngine.__doc__)"
# trigger via admin API: POST /benchmarks/run {suite_id, model_ids, budget_cap}
```

Benchmark rows record actual tokens, latency, cost and pass/fail. Mock runs are
flagged and excluded from production-evidence queries.

## Status without a credential

- Provider adapters, streaming, retries, breakers, usage accounting: implementation-complete, mock-verified.
- Real inference, real benchmarks, cost-sustainability report, scenarios A–D/G/H: **BLOCKED** (this file is the unblock).
