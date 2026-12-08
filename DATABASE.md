# Database (MVP)

SQLite (dev `./data/app.db`) or Postgres (prod via `DATABASE_URL`).

## Core tables
- organizations, users, organization_members, subscriptions, entitlements
- projects, workspaces
- conversations, messages
- providers, provider_credentials
- models, model_capabilities, model_pricing
- benchmark_suites, benchmark_cases, benchmark_runs, benchmark_results
- routing_policies, routing_decisions
- executions, execution_tasks, task_dependencies, agents, agent_runs, tool_calls, execution_events, artifacts
- usage_records, quota_reservations, audit_logs

## ERD (simplified)
```mermaid
erDiagram
  ORGANIZATION ||--o{ USER : has
  ORGANIZATION ||--o{ PROJECT : owns
  PROJECT ||--o{ WORKSPACE : contains
  USER ||--o{ CONVERSATION : creates
  CONVERSATION ||--o{ MESSAGE : has
  ORGANIZATION ||--o{ PROVIDER : owns
  PROVIDER ||--o{ MODEL : exposes
  USER ||--o{ EXECUTION : runs
  EXECUTION ||--o{ EXECUTION_TASK : contains
  EXECUTION_TASK ||--o{ TASK_DEPENDENCY : depends
  EXECUTION ||--o{ AGENT_RUN : uses
  EXECUTION ||--o{ EXECUTION_EVENT : emits
  EXECUTION ||--o{ ARTIFACT : produces
  EXECUTION ||--o{ USAGE_RECORD : costs
```

## Table purposes
- entitlements: tier + allowed modes + limits per org/user.
- routing_decisions: persisted candidate ranking + rationale + estimated cost.
- execution_events: append-only SSE source for execution progress.
- usage_records: token/cost accounting per model/provider.