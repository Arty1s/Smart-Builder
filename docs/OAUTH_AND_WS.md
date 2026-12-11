# OAuth/OIDC and WebSocket Notes

## OAuth / OIDC status

OAuth/OIDC login is **not implemented** in this release. The platform currently
authenticates users with email/password JWT sessions and API keys (`sk_live_`).
Generic integration points are reserved so a provider can be wired later without
schema changes:

- Environment variables (planned): `OIDC_ISSUER`, `OIDC_CLIENT_ID`,
  `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI`, `OIDC_SCOPES`.
- Endpoints (planned): `/auth/oidc/authorize`, `/auth/oidc/callback`,
  `/auth/oidc/logout`.
- Design: authorization-code flow with PKCE and a `state` parameter validated
  against a short-lived, httpOnly cookie; ID token verified via JWKS from
  `{issuer}/.well-known/openid-configuration`; user info mapped by `sub`/`email`.
- Why blocked: no provider client credentials are available in this environment.
  Registering an OAuth client requires an external identity provider and
  operator-supplied `client_id`/`client_secret`. No credentials are fabricated.
  Until those are provided, only local auth and API keys are supported.

## WebSocket

Endpoint: `GET /api/v1/executions/{id}/events/ws`

Auth: `?api_key=sk_live_...` query parameter, or a token in the
`Sec-WebSocket-Protocol` header. Organization scoping is enforced: unknown or
foreign executions close with code 4404; auth failures close with 4401.

Frames: JSON objects with `{"type": "event", ...}` for stored events; a
`{"type": "ping"}` heartbeat every 15 seconds; connection closes with code 1000
when the execution reaches a terminal status. Only one connection per identity
per execution is allowed (second connection closes 4429).

## OTLP export

Set `OTEL_EXPORTER_OTLP_ENDPOINT` (e.g. `http://localhost:4318`). When unset
the exporter is disabled and logs once. Spans are batched (max 200) and flushed
every 2 seconds by a background thread; the in-memory queue is a drop-oldest
ring of 1000.

## SMTP email

Set `EMAIL_SMTP_HOST`, `EMAIL_SMTP_PORT`, `EMAIL_SMTP_USER`, `EMAIL_SMTP_PASS`,
`EMAIL_SMTP_FROM`. When unset, `email.send` returns
`{"sent": false, "reason": "email transport not configured"}`. In dev
(`ALLOW_DEV_DEFAULTS=true`) with `EMAIL_DEV_TOKENS_IN_RESPONSE=true`, the message
is logged at WARNING for local development only.
