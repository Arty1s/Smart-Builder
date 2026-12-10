#!/usr/bin/env bash
# One-time (idempotent) server setup. Safe to re-run.
# Usage: sudo DOMAIN=app.example.com bash deploy/bootstrap.sh
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/smart-builder}"
REPO_URL="${REPO_URL:-https://github.com/arty1s/smart-builder.git}"
BRANCH="${BRANCH:-main}"

if ! command -v git >/dev/null 2>&1; then apt-get update -qq && apt-get install -y -qq git; fi

if ! command -v docker >/dev/null 2>&1; then
  echo "[bootstrap] installing Docker"
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker >/dev/null 2>&1 || true

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow OpenSSH >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow 443/udp >/dev/null
fi

if [ ! -d "$APP_DIR/.git" ]; then
  echo "[bootstrap] cloning $REPO_URL into $APP_DIR"
  git clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"

ENV_FILE=deploy/.env
if [ ! -f "$ENV_FILE" ]; then
  : "${DOMAIN:?DOMAIN is required on first run}"
  echo "[bootstrap] creating $ENV_FILE with fresh secrets"
  cp deploy/.env.example "$ENV_FILE"
  rand() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
  fernet=$(openssl rand -base64 32 | tr '+/' '-_')
  sed -i \
    -e "s|^DOMAIN=.*|DOMAIN=${DOMAIN}|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(rand 40)|" \
    -e "s|^JWT_SECRET=.*|JWT_SECRET=$(rand 64)|" \
    -e "s|^CREDENTIALS_KEY=.*|CREDENTIALS_KEY=${fernet}|" \
    "$ENV_FILE"
  if systemctl is-active --quiet caddy 2>/dev/null; then mode=host; else mode=bundled; fi
  sed -i "s|^PROXY_MODE=.*|PROXY_MODE=${mode}|" "$ENV_FILE"
  echo "[bootstrap] PROXY_MODE=${mode}"
  chmod 600 "$ENV_FILE"
elif [ -n "${DOMAIN:-}" ]; then
  sed -i "s|^DOMAIN=.*|DOMAIN=${DOMAIN}|" "$ENV_FILE"
fi

bash deploy/deploy.sh

if grep -q '^PROXY_MODE=host' "$ENV_FILE"; then
  bash deploy/host-caddy.sh
fi
