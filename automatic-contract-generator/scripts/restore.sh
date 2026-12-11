#!/usr/bin/env bash
# Restore a backup made by backup.sh. REPLACES the current database contents.
# Usage: scripts/restore.sh backups/contracts-db-YYYYMMDD-HHMMSS.sql.gz
set -euo pipefail
file="${1:?give the backup file}"
read -r -p "This replaces ALL current data with $file. Type RESTORE to continue: " ok
[ "$ok" = "RESTORE" ] || { echo "Cancelled."; exit 1; }
docker compose stop app
docker compose exec -T db psql -U contracts -d postgres -c "DROP DATABASE IF EXISTS contracts;" -c "CREATE DATABASE contracts OWNER contracts;"
gunzip -c "$file" | docker compose exec -T db psql -U contracts -d contracts -q
docker compose start app
echo "Restored."
