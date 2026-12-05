#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

COMPOSE=(docker compose --env-file .env.server -f deploy/compose.server.yml)
CHECK_EIS=0
for arg in "$@"; do
  case "$arg" in
    --check-eis) CHECK_EIS=1 ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done

if [[ ! -f .env.server ]]; then
  echo "Missing .env.server. Copy .env.server.example and set production secrets first." >&2
  exit 2
fi
if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "Docker Engine is unavailable. Install/start Docker before deployment." >&2
  exit 2
fi

# Fail before touching running services if the Compose file or environment is invalid.
"${COMPOSE[@]}" config --quiet

# Keep a database snapshot before replacing an already-running application.
if "${COMPOSE[@]}" exec -T postgres pg_isready -q >/dev/null 2>&1; then
  echo "Creating pre-deploy PostgreSQL backup..."
  ./deploy/backup-postgres.sh
fi

echo "Building and starting TenderOS services..."
"${COMPOSE[@]}" up -d --build

echo "Waiting for backend health..."
for attempt in $(seq 1 60); do
  if "${COMPOSE[@]}" exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" >/dev/null 2>&1; then
    break
  fi
  if [[ "$attempt" -eq 60 ]]; then
    echo "Backend did not become healthy. Inspect: docker compose -f deploy/compose.server.yml logs backend" >&2
    exit 1
  fi
  sleep 3
done

if [[ "$CHECK_EIS" -eq 1 ]]; then
  echo "Running live EIS 44-FZ/223-FZ diagnostics from the backend container..."
  "${COMPOSE[@]}" exec -T backend python scripts/check_eis_connection.py --include-protocols
fi

"${COMPOSE[@]}" ps
echo "TenderOS deployment completed."
