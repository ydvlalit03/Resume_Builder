# Deploying to a VPS (T4.6)

One small VPS runs everything with Docker Compose. Caddy is the only thing exposed: it
gets TLS certificates automatically and puts basic auth in front of the whole app.

```
internet ──443──▶ caddy ──▶ web (Next.js)
                     └────▶ api (FastAPI) ──▶ db (Postgres)        [backend: internal]
                                └─────────▶ compiler (Tectonic)   [compiler_net: internal]
                  backup ──▶ db   nightly pg_dump into deploy/backups/
```

## What you need

- A VPS with 2 GB RAM or more (Ubuntu 24.04), Docker Engine and the compose plugin.
- A domain name with an A record (and AAAA if you have IPv6) pointing at the VPS.
- Ports 80 and 443 open in the VPS firewall. Nothing else needs to be open except SSH.

## First deploy

```bash
git clone https://github.com/ydvlalit03/smthing.git && cd smthing
cp deploy/.env.example deploy/.env && chmod 600 deploy/.env
docker run --rm caddy:2.10-alpine caddy hash-password --plaintext 'a-strong-password'
# edit deploy/.env: DOMAIN, BASIC_AUTH_USER, BASIC_AUTH_HASH (in single quotes),
# POSTGRES_PASSWORD (openssl rand -hex 24), GROQ_API_KEY, GITHUB_TOKEN
./deploy/deploy.sh
```

The first build takes a few minutes (the compiler image downloads and pre-warms the TeX
bundle). `deploy.sh` waits until `https://DOMAIN/api/v1/health` answers through Caddy.

## Updating

```bash
./deploy/deploy.sh
```

It pulls `main`, takes a backup, rebuilds, restarts, and checks health. Database
migrations run automatically when the API container starts.

## Backups

- The `backup` service writes `deploy/backups/resume_<UTC time>.sql.gz` every night at
  `BACKUP_HOUR_UTC` and deletes dumps older than `BACKUP_KEEP_DAYS`.
- Backups on the same disk do not survive losing the server. Copy them off, for example
  with a daily cron on your laptop:
  `rsync -a vps:smthing/deploy/backups/ ~/resume-backups/`
- One-off backup: `docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env exec backup sh /backup-loop.sh now`

## Restoring

```bash
./deploy/restore.sh deploy/backups/resume_20261030T210000Z.sql.gz
```

This replaces all current data with the dump. Tested on 2026-10-30 by deleting the
database volume, starting a fresh database, and restoring: the resume came back and
exported.

## Checked locally (DOMAIN=localhost, Caddy's local CA)

| Check | Result |
|---|---|
| No or wrong credentials | 401 |
| `/api/v1/health` through Caddy | `{"status":"ok","db":"ok","compiler":"ok"}` |
| Security headers | HSTS, `X-Frame-Options: DENY`, `nosniff`, no `Server` |
| Create, compile, export, AI bullets through Caddy | all work |
| Compiler reaches the internet / the database | no / no |
| Secrets visible inside the compiler | none |
| Database ports published on the host | none |
| Backup, then delete the DB volume, then restore | data back, export works |

## Logs and status

```bash
C="docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env"
$C ps
$C logs -f api          # JSON lines with request_id, compile_ms, AI calls
$C logs --tail 50 caddy
```
