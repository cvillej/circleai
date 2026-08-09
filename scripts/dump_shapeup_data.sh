#!/usr/bin/env bash
# Dump shapeup schema DATA ONLY from a Postgres instance (default: repomagic source).
#
# Non-destructive: does not drop, truncate, or alter the source database.
# Schema is created via Alembic migrations (001, 002); this script exports rows only.
#
# Usage:
#   ./scripts/dump_shapeup_data.sh                    # uses SOURCE_* from .env
#   ./scripts/dump_shapeup_data.sh postgresql://...   # explicit connection URL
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
elif [[ -n "${SOURCE_DATABASE_URL:-}" ]]; then
  PG_URL="$SOURCE_DATABASE_URL"
elif [[ -n "${DATABASE_URL:-}" ]]; then
  # Fallback: strip SQLAlchemy driver prefix for pg_dump
  PG_URL="${DATABASE_URL/postgresql+psycopg:\/\//postgresql:\/\/}"
else
  echo "error: set SOURCE_DATABASE_URL in .env or pass a postgres URL" >&2
  exit 1
fi

# pg_dump expects postgresql:// not postgresql+psycopg://
PG_URL="${PG_URL/postgresql+psycopg:\/\//postgresql:\/\/}"

mkdir -p dumps
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="dumps/shapeup_data_${STAMP}.sql"

echo "Dumping shapeup schema (data only) to ${OUT}"
echo "Source: ${PG_URL%%@*}@***"

pg_dump "$PG_URL" \
  --schema=shapeup \
  --data-only \
  --no-owner \
  --no-acl \
  --file="$OUT"

echo "Done: ${OUT} ($(wc -c < "$OUT" | tr -d ' ') bytes)"
