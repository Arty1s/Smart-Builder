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
python seed.py            # optional: seed demo data
uvicorn app.main:app --reload --port 8000
```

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
- JWT returned by `/auth/login`; frontend stores in localStorage.
- Provider API keys are write-only and stored encrypted (Fernet, `CREDENTIALS_KEY`).
- Never commit `.env`. Generate `CREDENTIALS_KEY` with:
  ```python
  from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())
  ```

## Tests
```bash
cd backend
pytest -q
```