# Architecture Completion Matrix

Target: AI Orchestration Platform diagram. Status legend: **IMPLEMENTED AND VERIFIED** · **IMPLEMENTED BUT BLOCKED FROM LIVE VERIFICATION** · **NOT IMPLEMENTED** · **OPTIONAL AND DEFERRED**.
Verification: `audit/TEST_RESULTS.md`, `audit/VERIFICATION_REPORT.md`, `frontend/e2e/*` (6/6 Playwright specs passing).

## Client layer
| Component | Status | Evidence |
|---|---|---|
| Web app (chat, projects, files) | IMPLEMENTED AND VERIFIED | Playwright auth/chat/projects specs pass; 33 vitest tests |
| Project workspace (tasks, runs, artifacts) | IMPLEMENTED AND VERIFIED | E2E create→workspace→memory→delete passes |
| External API (REST + SSE) | IMPLEMENTED AND VERIFIED | `/api/v1` + API keys, 23 tests, docs/EXTERNAL_API.md. WebSocket: NOT IMPLEMENTED (SSE covers streaming) |
| Admin panel (models, usage, billing) | IMPLEMENTED AND VERIFIED | Observability/keys/billing views, Playwright settings spec |

## 1. Access & Gateway
| Component | Status | Evidence |
|---|---|---|
| Auth (JWT + cookie) | IMPLEMENTED AND VERIFIED | rotation, CSRF, 60-min TTL, session inventory/revoke |
| OAuth | NOT IMPLEMENTED | documented; JWT only |
| Rate limiting | IMPLEMENTED AND VERIFIED | in-process + Redis path; per-key limits |
| Request validation + body limits | IMPLEMENTED AND VERIFIED | 2MB JSON / 12MB upload; chunked-request 413 edge = open P2 |
| Logging/correlation | IMPLEMENTED AND VERIFIED | correlation IDs, redaction, span store |

## 2. Request Processing
| Component | Status | Evidence |
|---|---|---|
| Task analyzer | IMPLEMENTED AND VERIFIED | deterministic + optional model hook (off) |
| Execution planner | IMPLEMENTED AND VERIFIED | DAG, conditional tasks, bounded replan (1/task, 3/run) |
| Context builder | IMPLEMENTED AND VERIFIED | priority segments, token budget, project/history/memory/prefs, untrusted wrapping |
| Persistent memory + RAG | IMPLEMENTED AND VERIFIED | hashv1 embeddings, chunking, tenant+project filtered retrieval, 18 tests |

## 3. Model Router
| Component | Status | Evidence |
|---|---|---|
| Eligibility filters | IMPLEMENTED AND VERIFIED | capability/context/tools/entitlement/budget |
| Ranking strategies | IMPLEMENTED AND VERIFIED | AUTO/QUALITY/BALANCED/EFFICIENCY/FASTEST/MANUAL materially differ |
| Explainability + decision records | IMPLEMENTED AND VERIFIED | candidates, rejected reasons, assumptions flagged |
| Measured-evidence routing | IMPLEMENTED BUT BLOCKED FROM LIVE VERIFICATION | history blend works; no real benchmark data without provider key |

## 4. Execution Engines
| Component | Status | Evidence |
|---|---|---|
| Single model | IMPLEMENTED AND VERIFIED | E2E chat completes via worker |
| Same-model agents | IMPLEMENTED AND VERIFIED | 3-task DAG, handoffs, 17 tests |
| Multi-model agents | IMPLEMENTED AND VERIFIED | per-task model assignment + handoff |
| Auto mode | IMPLEMENTED AND VERIFIED | planner decides; bounded |
| Real provider inference | IMPLEMENTED BUT BLOCKED FROM LIVE VERIFICATION | adapters (OpenAI-compatible/Anthropic/Gemini/OpenAI/OpenRouter/local), circuit breaker, fallback, streaming, usage; **no API key in environment** |

## 5. Model Execution Layer
| Component | Status | Evidence |
|---|---|---|
| Provider abstraction | IMPLEMENTED AND VERIFIED | mock transport tests |
| Usage limits + retries/fallbacks | IMPLEMENTED AND VERIFIED | budget race tests, breaker tests |
| Monitoring | IMPLEMENTED AND VERIFIED | traces, provider metrics (avg/failures), bounded ring |

## 6. Validation & Result
| Component | Status | Evidence |
|---|---|---|
| Deliverable-aware validation | IMPLEMENTED AND VERIFIED | software/research/numeric/writing checks, 25 tests |
| Verification ladder | IMPLEMENTED AND VERIFIED | VERIFIED/PARTIALLY/UNVERIFIED/FAILED with evidence |
| Bounded correction | IMPLEMENTED AND VERIFIED | retries + escalation caps |
| Result aggregation / artifact delivery | IMPLEMENTED AND VERIFIED | partial outputs preserved on failure; storage-backed downloads |

## Right column — Model Intelligence
| Component | Status | Evidence |
|---|---|---|
| Model registry | IMPLEMENTED AND VERIFIED | capability/pricing/availability, declared vs measured |
| Benchmark engine | IMPLEMENTED AND VERIFIED (harness) | versioned suites, budgets, deterministic scoring; **real measurements BLOCKED (no key)** |
| Model discovery | IMPLEMENTED AND VERIFIED | `/models` discovery, verified=false gate |
| Performance analytics | IMPLEMENTED AND VERIFIED | telemetry aggregation from usage/executions |
| Routing rules | IMPLEMENTED AND VERIFIED | org policies + per-request strategy |

## Data Layer
| Component | Status | Evidence |
|---|---|---|
| PostgreSQL | IMPLEMENTED BUT BLOCKED FROM LIVE VERIFICATION | migrations 0001→0008 verified on SQLite; psycopg2 added; **no Postgres running here** |
| Redis | IMPLEMENTED BUT BLOCKED FROM LIVE VERIFICATION | adapter + memory fallback; **redis module absent in venv** |
| S3 object storage | IMPLEMENTED AND VERIFIED (local backend) | S3 adapter via boto3 + local backend; tenant keys enforced via `tenant_key` |
| Vector DB | IMPLEMENTED AND VERIFIED (embedded) | hashv1 embeddings in DB; pgvector OPTIONAL AND DEFERRED |

## Infrastructure & Ops
| Component | Status | Evidence |
|---|---|---|
| Docker/containers | IMPLEMENTED BUT BLOCKED FROM LIVE VERIFICATION | Dockerfiles + compose; **daemon unavailable** |
| Background workers | IMPLEMENTED AND VERIFIED | `backend/worker.py`, recovery, E2E proves completion |
| CI/CD | IMPLEMENTED (workflow committed) | `.github/workflows/ci.yml` backend+frontend+build; not yet run on GitHub |
| Kubernetes | OPTIONAL AND DEFERRED | not a launch dependency |
| Monitoring & logs | IMPLEMENTED AND VERIFIED | traces/metrics/readyz; OTel export = NOT IMPLEMENTED (JSON trace store instead) |

## Security & Commercial
| Component | Status | Evidence |
|---|---|---|
| Tenant isolation | IMPLEMENTED AND VERIFIED | memory/docs/artifacts/v1; cross-org 404s incl. ownerless artifacts (fixed in this pass) |
| API keys | IMPLEMENTED AND VERIFIED | hashed, scoped, revocable, one-time secret |
| Email verify / password reset | IMPLEMENTED AND VERIFIED | single-use tokens; no email transport (dev returns token) |
| Billing lifecycle | IMPLEMENTED AND VERIFIED (test mode) | plans, invoices, idempotent signed webhooks; **live payments NOT IMPLEMENTED by design** |
| OAuth | NOT IMPLEMENTED | needs provider credentials/decision |

## Owner blockers (exact actions)
1. **`OPENCODE_API_KEY`** (or any provider key) → real inference, benchmark measurements, live acceptance scenarios A–E.
2. **Docker Desktop running** → containerized Postgres/Redis/S3 validation.
3. **Billing provider credentials + commercial approval** → live subscription flow (test mode works now).
4. **Email transport** (SMTP/API) → verification/reset delivery.
5. **Mascot PNG** → `frontend/public/skept-owl.png`.
