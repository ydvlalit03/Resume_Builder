#!/bin/sh
# Restore a backup into the running database (T4.6). Overwrites current data.
#   ./deploy/restore.sh deploy/backups/resume_20261030T210000Z.sql.gz
set -eu
dump="${1:?usage: restore.sh <backup.sql.gz>}"
[ -f "$dump" ] || { echo "no such file: $dump" >&2; exit 1; }
cd "$(dirname "$0")/.."
compose="docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env"

echo "Restoring $dump into the live database. Current data will be replaced."
# The dump was made with --clean --if-exists, so it drops and recreates every table.
gunzip -c "$dump" | $compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
echo "Restored. Resumes now in the database:"
$compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from resumes where deleted_at is null"'
