#!/usr/bin/env bash
# Add/refresh the smart-builder site block in the host's Caddy (systemd) config.
# Other sites in the Caddyfile are left untouched. Backs up first; rolls back if
# the new config does not validate.
set -euo pipefail
cd "${APP_DIR:-/opt/smart-builder}"
set -a; . deploy/.env; set +a

CADDYFILE="${HOST_CADDYFILE:-/etc/caddy/Caddyfile}"
[ -f "$CADDYFILE" ] || { echo "[caddy] $CADDYFILE not found"; exit 1; }

block=$(sed -e "s|__DOMAIN__|${DOMAIN}|" -e "s|__API_PORT__|${API_PORT:-8300}|" \
            -e "s|__WEB_PORT__|${WEB_PORT:-3300}|" deploy/Caddyfile.host.tmpl)

tmp=$(mktemp)
# Drop any previous smart-builder block, then append the fresh one.
awk '/^# >>> smart-builder/{skip=1} !skip{print} /^# <<< smart-builder/{skip=0}' "$CADDYFILE" > "$tmp"
printf '\n%s\n' "$block" >> "$tmp"

if cmp -s "$tmp" "$CADDYFILE"; then
  echo "[caddy] host Caddyfile already up to date"; rm -f "$tmp"; exit 0
fi

backup="$CADDYFILE.bak.$(date +%Y%m%d-%H%M%S)"
cp "$CADDYFILE" "$backup"
cp "$tmp" "$CADDYFILE"; rm -f "$tmp"
if caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1; then
  systemctl reload caddy
  echo "[caddy] site block for $DOMAIN installed (backup: $backup)"
else
  cp "$backup" "$CADDYFILE"
  echo "[caddy] new config failed validation; restored $backup"
  caddy validate --config "$CADDYFILE" --adapter caddyfile || true
  exit 1
fi
