#!/usr/bin/env bash
# Full Postgres backup for the circleai database (all current and future schemas).
#
# Non-destructive: exports schema + data only; does not alter the source database.
#
# Usage:
#   ./scripts/backup_postgres.sh                    # uses DATABASE_URL from .env
#   ./scripts/backup_postgres.sh postgresql://...   # explicit connection URL
#
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

if [[ $# -ge 1 ]]; then
  PG_URL="$1"
elif [[ -n "${DATABASE_URL:-}" ]]; then
  PG_URL="$DATABASE_URL"
else
  echo "error: set DATABASE_URL in .env or pass a postgres URL" >&2
  exit 1
fi

# pg_dump expects postgresql:// not postgresql+psycopg://
PG_URL="${PG_URL/postgresql+psycopg:/postgresql:}"

if ! command -v pg_dump >/dev/null 2>&1; then
  echo "error: pg_dump not found; install PostgreSQL client tools" >&2
  exit 1
fi

mkdir -p backup
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="backup/circleai_${STAMP}.sql"

echo "Backing up circleai database to ${OUT}"
echo "Source: ${PG_URL%%@*}@***"

pg_dump "$PG_URL" \
  --no-owner \
  --no-acl \
  --file="$OUT"

echo "Done: ${OUT} ($(wc -c < "$OUT" | tr -d ' ') bytes)"
