#!/usr/bin/env bash
# Pull the latest main and (re)start the stack. Run on the server from anywhere.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/smart-builder}"
BRANCH="${BRANCH:-main}"
cd "$APP_DIR"

echo "[deploy] updating to origin/$BRANCH"
git fetch --prune origin "$BRANCH"
git reset --hard "origin/$BRANCH"

COMPOSE=(docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env)
if grep -q '^PROXY_MODE=bundled' deploy/.env; then COMPOSE+=(--profile bundled-proxy); fi
"${COMPOSE[@]}" build --pull
"${COMPOSE[@]}" up -d --remove-orphans
docker image prune -f >/dev/null

echo "[deploy] waiting for the API to report healthy"
for _ in $(seq 1 60); do
  status=$(docker inspect -f '{{.State.Health.Status}}' "$("${COMPOSE[@]}" ps -q api)" 2>/dev/null || echo starting)
  [ "$status" = "healthy" ] && break
  sleep 5
done
"${COMPOSE[@]}" ps
if [ "$status" != "healthy" ]; then
  echo "[deploy] API not healthy; recent logs:"
  "${COMPOSE[@]}" logs --tail=80 api
  exit 1
fi
echo "[deploy] done: $(git rev-parse --short HEAD) is live"
