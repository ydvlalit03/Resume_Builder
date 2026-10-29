#!/bin/sh
# Deploy or update on the VPS (T4.6). Run from anywhere inside the repo checkout:
#   ./deploy/deploy.sh            pull main, rebuild, restart, check health
set -eu
cd "$(dirname "$0")/.."
compose="docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env"

[ -f deploy/.env ] || { echo "deploy/.env missing: cp deploy/.env.example deploy/.env" >&2; exit 1; }

git fetch origin main
git checkout main
git pull --ff-only origin main

# Back up before changing anything (migrations run on api start).
if $compose ps --status running db >/dev/null 2>&1 && $compose ps --status running backup | grep -q backup; then
  $compose exec -T backup sh /backup-loop.sh now
fi

$compose build
$compose up -d --remove-orphans
$compose ps

domain=$(grep '^DOMAIN=' deploy/.env | cut -d= -f2)
user=$(grep '^BASIC_AUTH_USER=' deploy/.env | cut -d= -f2)
echo "Waiting for https://$domain/api/v1/health ..."
for _ in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "https://$domain/api/v1/health" || true)
  # 401 = Caddy is up and basic auth works; the API health is checked by its healthcheck.
  if [ "$code" = "401" ] && $compose ps api | grep -q healthy; then
    echo "Deployed. Open https://$domain and log in as $user."
    exit 0
  fi
  sleep 5
done
echo "Health check did not pass; see: $compose logs --tail 100" >&2
exit 1
