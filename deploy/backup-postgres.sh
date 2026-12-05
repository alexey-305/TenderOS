#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
mkdir -p "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TARGET="$BACKUP_DIR/tenderos-postgres-$STAMP.dump"

docker compose --env-file .env.server -f deploy/compose.server.yml \
  exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$TARGET"

if [[ ! -s "$TARGET" ]]; then
  rm -f "$TARGET"
  echo "Backup file is empty; backup failed." >&2
  exit 1
fi

echo "PostgreSQL backup created: $TARGET"
