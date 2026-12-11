#!/usr/bin/env bash
# Full server backup: PostgreSQL dump (all accounts' data). Keep the file private.
# Usage: scripts/backup.sh [output-dir]      (run next to docker-compose.yml)
set -euo pipefail
out="${1:-backups}"
mkdir -p "$out"
chmod 700 "$out"
stamp="$(date +%Y%m%d-%H%M%S)"
file="$out/contracts-db-$stamp.sql.gz"
docker compose exec -T db pg_dump -U contracts -d contracts --no-owner | gzip > "$file"
chmod 600 "$file"
echo "Saved $file"
# Keep the newest 30 backups.
ls -1t "$out"/contracts-db-*.sql.gz 2>/dev/null | tail -n +31 | xargs -r rm --
