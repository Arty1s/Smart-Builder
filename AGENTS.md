# Agents & Ownership

## Agent hierarchy
- Beam-DB: backend/app/models.py, backend/alembic/*, backend/seed.py, docker-compose.yml, .env.example
- HY4-Providers: backend/app/services/providers/*, registry.py, discovery.py, benchmarks.py
- HY4-Intelligence: analyzer.py, planner.py, router.py, validation.py
- HY4-Execution: orchestration.py, tools_registry.py, workers/runner.py, usage.py, billing.py
- Beam-API: backend/app/core/*, db.py, schemas/*, api/*, main.py, requirements.txt, tests/*
- Beam-Frontend: frontend/* (all), root docs *.md

## File ownership
Exclusive ownership; do not edit files outside your scope. Frontend owns frontend/* plus root docs.

## How to add a provider
1. Implement an adapter in backend/app/services/providers/ extending ProviderAdapter.
2. Register in provider gateway factory by kind.
3. Add DB row via /providers (admin). Store api_key (encrypted).
4. Run discovery to populate models.

## How to add a tool
1. Add tool function in backend/app/services/tools_registry.py with schema.
2. Register in ToolRegistry with name, description, handler.
3. Enforce sandbox/SSRF guards; record usage.