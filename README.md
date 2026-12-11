# Intelligent AI Orchestration Platform (MVP)

## Stack
- Backend: FastAPI (Python 3.11+), SQLAlchemy, SQLite (dev) / Postgres (prod)
- Frontend: Next.js 14 + TypeScript + Tailwind (minimal dark theme)
- Auth: JWT + bcrypt, RBAC admin/member

## Local development

### Backend
```bash
cd backend
pip install -r requirements.txt
python seed.py            # optional: seed demo data (SKEPT_SEED_DEMO_PROJECTS=1 for gallery demo)
uvicorn app.main:app --reload --port 8000
python worker.py           # background execution worker (required for runs to complete)
```
Run the worker in a second terminal. `python worker.py --once` processes one batch (cron-friendly).

### Frontend
```bash
cd frontend
npm install
npm run dev
```
Frontend defaults to `NEXT_PUBLIC_API_URL=http://localhost:8000`.

### Docker Compose
```bash
cp .env.example .env
# edit .env (JWT_SECRET, CREDENTIALS_KEY, etc.)
docker compose up --build
```
Services: db (5432), redis (6379), api (8000), worker, frontend (3000).

## Credentials
- Register via `/auth/register` or seed script demo users (see `backend/seed.py`).
- JWT is issued as an HttpOnly cookie; the frontend authenticates via cookies + CSRF header (no localStorage token).
- Provider API keys are write-only and stored encrypted (Fernet, `CREDENTIALS_KEY`).
- Per-user API keys for the external API: Settings → API keys (`sk_live_…`, shown once, scoped).
- Never commit `.env`. Generate `CREDENTIALS_KEY` with:
  ```python
  from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())
  ```

## Tests
```bash
cd backend
pytest -q
```