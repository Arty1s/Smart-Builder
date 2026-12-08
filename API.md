# API Reference (MVP)

Base URL: `http://localhost:8000`. Auth: `Authorization: Bearer <jwt>` where noted.

## Health
| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | /healthz | none | liveness |
| GET | /readyz | none | DB readiness |

## Auth
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | /auth/register | none | create user/org |
| POST | /auth/login | none | returns access_token |
| GET | /auth/me | user | current user |

## Projects
| Method | Path | Auth |
|---|---|---|
| GET | /projects | user |
| POST | /projects | user |
| GET | /projects/{id} | user |
| PATCH | /projects/{id} | user |
| DELETE | /projects/{id} | user |
| GET | /projects/{id}/workspaces | user |
| POST | /projects/{id}/workspaces | user |
| PATCH | /projects/{id}/workspaces/{workspace_id} | user |
| DELETE | /projects/{id}/workspaces/{workspace_id} | user |

## Conversations
| Method | Path | Auth |
|---|---|---|
| GET | /conversations | user |
| POST | /conversations | user |
| GET | /conversations/{id} | user |
| PATCH | /conversations/{id} | user |
| DELETE | /conversations/{id} | user |
| GET | /conversations/{id}/messages | user |
| POST | /conversations/{id}/messages | user |

## Providers
| Method | Path | Auth |
|---|---|---|
| GET | /providers | user |
| POST | /providers | admin |
| GET | /providers/{id} | user |
| PATCH | /providers/{id} | admin |
| DELETE | /providers/{id} | admin |
| POST | /providers/{id}/test | admin |

## Models
| Method | Path | Auth |
|---|---|---|
| GET | /models | user |
| POST | /models | admin |
| GET | /models/{id} | user |
| POST | /models/{id}/test | user |

## Executions
| Method | Path | Auth |
|---|---|---|
| POST | /executions | user |
| GET | /executions | user |
| GET | /executions/history | user |
| GET | /executions/{id} | user |
| POST | /executions/{id}/cancel | user |
| GET | /executions/{id}/events | user (SSE) |

## Admin
| Method | Path | Auth |
|---|---|---|
| GET | /admin/entitlements | user |
| PUT | /admin/entitlements | admin |
| GET | /admin/limits | user |
| PUT | /admin/limits | admin |
| GET | /admin/health | admin |
| POST | /admin/benchmarks/trigger | admin |