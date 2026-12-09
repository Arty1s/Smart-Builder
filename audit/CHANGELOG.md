# Changelog (audit 2026-12-10)
Baseline: 550a72a. All changes pushed to `main` (see git log).

## Security
- Fail-fast secrets everywhere unless `ALLOW_DEV_DEFAULTS=true`; safe templates (root `.env.example` production-first, invalid placeholders).
- Central CSRF middleware for cookie-auth mutations; login/register exempt; CSRF test corrections.
- Access TTL 1440→60min; provider base URLs deny private hosts by default.
- Pydantic max_length on prompts/names/URLs; generic register + error messages; opaque artifact filenames.
- Seed refuses production without `SEED_ALLOW_PROD=1`; local dev uses gitignored `backend/.env`.
- Added `redis`, `psycopg2-binary` to requirements.
- Audit hooks on providers/models/entitlements/limits.

## Reliability / correctness
- Cost integrity: worker prices real tokens from registry; unknown-cost flagged + counted conservatively; usage rows carry model provenance + mock flags; no-same-model escalation; assumption flags in router breakdowns.
- `GET /executions/{id}/events/list` JSON; dashboard uses it (capped, empty states).
- Quota/entitlement failures re-raised (no silent bypass); benchmark org assertion; tenant-scoped artifacts + thumbnails; pagination on lists; portable worker SQL; SSE heartbeat; 5MB artifact cap; artifact base64 decode fix.
- Monthly reports count COMPLETED only (test locks it).
- Migration 0005 (gallery fields) + live dev DB healed in place; scratch upgrades verified to head.

## Product / UX
- Cookie-only auth (localStorage tokens removed); live-verified login→chat→create→cancel with zero Bearer use.
- Sidebar conversation resume (?conversationId); ProjectChat streams results; execution human-readable summary default; plain-language stage mapping; category placeholder persists; draft preservation; retry guards.
- Dialog confirms replace confirm()/alert(); focus trap + aria; labels associated; mobile drawer nav; light/dark token contrast fixes; theme via provider; EmptyState unified; evidence legend; honest gap labels; settings admin-gating.
- Monthly 404 → empty state; object URL cleanup; dedupe guards; settings theme via provider.
- `/health` alias; mobile drawer; dead `Shell.tsx` removed.

## Deferred (documented, not done)
Worker superadmin scoping, password-change/session inventory, global body cap (proxy-level), DNS pinning, untrusted envelope for all tool outputs, backup test, bundle splitting, Redis-required limits, "/" shortcut scope, touch targets on dense rows, lockfile.
