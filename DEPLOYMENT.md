# Deployment Guide

## Development
- Copy `.env.example` to `.env` (or set env vars).
- Backend: `cd backend && pip install -r requirements.txt && python -m uvicorn app.main:app --reload`
- Frontend: `cd frontend && npm install && npm run dev`
- Default DB is SQLite at `./data/app.db`; Redis optional (in-memory fallback).

## Production
- **Server deploys (Docker Compose, HTTPS, auto-deploy on merge, moving servers/domains): see [`deploy/README.md`](deploy/README.md).**
- Set `ENV=production` (or `APP_ENV=production`).
- Provide strong `JWT_SECRET` (>=32 chars), valid `CREDENTIALS_KEY` (Fernet), explicit `CORS_ORIGINS`.
- Use PostgreSQL via `DATABASE_URL` and Redis via `REDIS_URL`.
- Run behind a reverse proxy with TLS. Enable cookie auth (`COOKIE_AUTH_ENABLED=true`).
- Run DB migrations: `cd backend/alembic && alembic -c alembic.ini upgrade head` (or `alembic -c backend/alembic/alembic.ini upgrade head` from repo root).

## Environment variables
| Var | Dev default | Prod requirement |
|---|---|---|
| ENV / APP_ENV | dev | production |
| DATABASE_URL | sqlite:///./data/app.db | postgresql://... |
| REDIS_URL | redis://localhost:6379/0 | redis://... (optional, fallback) |
| JWT_SECRET | dev placeholder | strong secret |
| CREDENTIALS_KEY | dev Fernet key | generated Fernet key |
| CORS_ORIGINS | * | explicit allowlist |
| RATE_LIMIT_PER_MIN | 120 | as needed |
| LOGIN_RATE_LIMIT_PER_MIN | 10 | as needed |
| OPENCODE_BASE_URL | https://api.opencode.example | provider URL |
| OPENCODE_API_KEY | (empty) | required for real inference |
| STORAGE_PATH | ./data/storage | persistent path |