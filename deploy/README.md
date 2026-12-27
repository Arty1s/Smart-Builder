# Production deploy (Docker Compose)

Everything host-specific lives in **`deploy/.env` on the server** (domain, ports, secrets).
The images contain no domain or secret, so moving to another server or domain is a config change.

```
Internet ─▶ Caddy (HTTPS, 80/443) ─┬─ /api/* ─▶ api      (FastAPI, 127.0.0.1:8300)
                                   └─ /*     ─▶ frontend (Next.js, 127.0.0.1:3300)
             api + worker ─▶ db (Postgres 16) + redis      (internal network only)
```

| File | Purpose |
|---|---|
| `docker-compose.prod.yml` | db, redis, api, worker, frontend (+ optional bundled Caddy) |
| `.env.example` | Template for `deploy/.env` |
| `bootstrap.sh` | Idempotent server setup: Docker, clone to `/opt/smart-builder`, generate `.env` + secrets, deploy, wire the proxy |
| `deploy.sh` | Pull `origin/main`, rebuild, restart, wait for health |
| `host-caddy.sh` | Adds a marked `smart-builder` site block to the host's `/etc/caddy/Caddyfile` (other sites untouched; backup + validate + rollback) |
| `backup.sh` | `pg_dump` + uploaded files into `backups/` |

**Proxy modes** (`PROXY_MODE` in `deploy/.env`, auto-detected on first bootstrap):
- `host`: a Caddy already runs on the server (systemd) and serves other sites. The stack only listens on loopback ports and the host Caddy gets a site block.
- `bundled`: a fresh server with nothing on 80/443. Caddy runs inside the stack.

## Auto-deploy on merge (GitHub Actions)

`.github/workflows/deploy.yml` runs on every push to `main` (and manually via *Run workflow*).
It SSHes into the server and runs `bootstrap.sh`, which handles first-time setup and redeploys alike.
Until the secrets below exist it skips and passes.

**Repository → Settings → Secrets and variables → Actions:**

| Kind | Name | Value |
|---|---|---|
| Secret | `DEPLOY_HOST` | Server IP |
| Secret | `DEPLOY_USER` | `root` (or a sudo user) |
| Secret | `DEPLOY_SSH_KEY` | Private key of a dedicated deploy key (below) |
| Secret | `DEPLOY_PORT` | Optional, defaults to 22 |
| Variable | `DEPLOY_DOMAIN` | e.g. `app.example.com` |

Create the deploy key **on the server** (the private key never needs to touch your laptop):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/gh_deploy -N "" -C github-actions-deploy
cat ~/.ssh/gh_deploy.pub >> ~/.ssh/authorized_keys
cat ~/.ssh/gh_deploy      # copy the whole output into the DEPLOY_SSH_KEY secret
```

## DNS (Cloudflare)

Add an `A` record: name = your (sub)domain, content = server IP.
Start with **DNS only** (grey cloud) so Caddy can get its Let's Encrypt certificate directly.
If you later turn on the orange-cloud proxy, set **SSL/TLS → Full (strict)**. *Flexible* causes a redirect loop.

## Manual operations (on the server)

```bash
cd /opt/smart-builder
bash deploy/deploy.sh                                    # redeploy latest main
C="docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env"
$C ps                                                    # status
$C logs -f api worker                                    # logs
$C exec db psql -U app app -c "UPDATE users SET is_admin=true WHERE email='you@example.com';"  # make an admin
```

App settings such as `OPENCODE_API_KEY` go in `deploy/.env`. Run `deploy.sh` afterwards to apply them.

## Changing the domain

1. Point the new domain's `A` record at the server.
2. Update the `DEPLOY_DOMAIN` variable in GitHub and re-run the *Deploy* workflow. It rewrites `DOMAIN`
   in `deploy/.env`, rebuilds CORS, and refreshes the Caddy site block.
   (Manual: `sudo DOMAIN=new.example.com bash deploy/bootstrap.sh`.) Remove the old domain's block only if you
   added it by hand. The managed block is replaced automatically.

## Moving to a new server

1. On the old server: `bash deploy/backup.sh`, then copy `backups/*` **and `deploy/.env`** (it holds the
   JWT/encryption keys; without them stored provider credentials can't be decrypted) to the new server.
2. On the new server: `git clone https://github.com/arty1s/smart-builder /opt/smart-builder`,
   put the old `deploy/.env` in `deploy/`, and run `sudo bash deploy/bootstrap.sh`.
   `PROXY_MODE` is kept from the copied file, so set it to `bundled` if the new server has no Caddy.
3. Restore data:
   ```bash
   C="docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env"
   $C exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < backups/db-XXXX.dump
   $C exec -T api tar xzf - -C /data < backups/storage-XXXX.tgz
   ```
4. Update `DEPLOY_HOST` (and `DEPLOY_SSH_KEY` if needed) in GitHub, then point DNS at the new IP.

## Database migrations

On every start the api container runs `backend/scripts/prestart.py`. A fresh database is created from the models
and stamped at the latest Alembic revision. After that, each deploy runs `alembic upgrade head`.
New schema changes therefore need an Alembic revision in `backend/alembic/versions/`.

## Social hub browser

`/admin/social` plans posts for the company's social accounts. It never publishes by itself: when
a post is due it reminds the team, and a person posts it. The `social` container (Chromium,
`backend/Dockerfile.social`) is an optional helper that opens a site and fills the post in.

- Only the `api` container talks to it, on the compose network. No port is published.
- It is limited to 1.6 GB of memory and 1.5 CPUs, opens at most one browser, and none when idle.
- Saved logins are encrypted with `CREDENTIALS_KEY` in the database. Anyone with that key and a
  database copy can use the accounts, so keep backups and `deploy/.env` apart. A new key means
  logging in again.
- When a platform changes its post form, fix the steps in `backend/app/social/recipes.py`. Until
  then the person fills it in by hand.

## Blog, patch notes and newsletter

Written in `/admin/social`, public at `/blog` and `/newsletter`.

- Patch notes list the pull requests merged into `UPDATES_REPO` (default `arty1s/smart-builder`), read from
  GitHub without a login. If the repository becomes private, set `UPDATES_GITHUB_TOKEN` (read-only).
- Newsletters need `EMAIL_SMTP_HOST` and the other `EMAIL_SMTP_*` settings. Until then people can sign up, but nothing is
  sent. Afterwards, press "Ask to confirm" once: only confirmed addresses get newsletters.
- Links in emails use `FRONTEND_URL`, or `https://$DOMAIN`.

## Email

Nothing is emailed until `EMAIL_SMTP_HOST` is set in `deploy/.env` (see `EMAIL_SMTP_*` in
`backend/.env.example`). Until then a password reset request lands in `/admin/messages`, where an
admin creates a one-time link and emails it by hand. Once SMTP is set, the link is emailed at once.
