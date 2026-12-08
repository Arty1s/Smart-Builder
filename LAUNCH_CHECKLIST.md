# Launch Checklist

## Engineering
- [ ] Full backend test suite green
- [ ] Frontend build + tests green
- [ ] Migration `upgrade head` on scratch DB
- [ ] Worker recovery verified

## Infra
- [ ] PostgreSQL provisioned and reachable [BLOCKED: infra]
- [ ] Redis provisioned (optional) [BLOCKED: infra]
- [ ] TLS reverse proxy configured [BLOCKED: infra]
- [ ] Backups scheduled and tested

## Security
- [ ] Strong JWT_SECRET and CREDENTIALS_KEY set
- [ ] CORS allowlist configured (no wildcard)
- [ ] CSRF enabled
- [ ] Rate limits configured

## Provider
- [ ] OPENCODE_API_KEY present for real inference [BLOCKED: creds]
- [ ] Provider terms verified

## Billing
- [ ] Entitlements configured
- [ ] Usage tracking verified

## Ops
- [ ] /healthz, /readyz, /metrics reachable
- [ ] Correlation IDs in logs
- [ ] Backup/restore documented and tested