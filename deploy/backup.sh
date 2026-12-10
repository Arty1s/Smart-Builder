#!/usr/bin/env bash
# Dump Postgres + uploaded files to ./backups (run on the server). Used when moving servers.
set -euo pipefail
cd "${APP_DIR:-/opt/smart-builder}"
COMPOSE=(docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env)
if grep -q "^PROXY_MODE=bundled" deploy/.env; then COMPOSE+=(--profile bundled-proxy); fi
ts=$(date +%Y%m%d-%H%M%S); mkdir -p backups
"${COMPOSE[@]}" exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > "backups/db-$ts.dump"
"${COMPOSE[@]}" exec -T api tar czf - -C /data storage 2>/dev/null > "backups/storage-$ts.tgz" || true
echo "backups/db-$ts.dump"; echo "backups/storage-$ts.tgz"
