#!/bin/sh
# Runs in the `backup` service: one pg_dump per day at BACKUP_HOUR_UTC, old ones pruned.
# Also callable once by hand:  docker compose ... exec backup sh /backup-loop.sh now
set -eu

dump() {
  file="/backups/resume_$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
  pg_dump --no-owner --no-privileges --clean --if-exists | gzip -9 > "$file.tmp"
  mv "$file.tmp" "$file"   # a half-written dump never looks like a good one
  echo "backup: wrote $file ($(du -h "$file" | cut -f1))"
  find /backups -name 'resume_*.sql.gz' -mtime +"${BACKUP_KEEP_DAYS:-14}" -delete
}

if [ "${1:-}" = "now" ]; then
  dump
  exit 0
fi

while true; do
  now=$(date -u +%s)
  next=$(date -u -d "$(date -u +%Y-%m-%d) ${BACKUP_HOUR_UTC:-21}:00:00" +%s)
  [ "$next" -le "$now" ] && next=$((next + 86400))
  echo "backup: next run in $(( (next - now) / 60 )) min"
  sleep $((next - now))
  dump || echo "backup: FAILED" >&2
done
