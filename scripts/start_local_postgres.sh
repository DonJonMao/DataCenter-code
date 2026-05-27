#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="${PROJECT_ROOT:-/mnt/nvme/projects/DataCenter}"
RUNTIME_DIR="${RUNTIME_DIR:-$PROJECT_ROOT/data/artifacts/postgres_local}"
DATA_DIR="${DATA_DIR:-$RUNTIME_DIR/data}"
LOG_FILE="${LOG_FILE:-$RUNTIME_DIR/postgres.log}"
PORT="${PORT:-55432}"
DB_NAME="${DB_NAME:-datacenter_rag}"
DB_USER="${DB_USER:-datacenter}"

mkdir -p "$RUNTIME_DIR"

if ! command -v initdb >/dev/null 2>&1; then
  echo "initdb not found. Please install PostgreSQL server binaries first." >&2
  exit 1
fi

if ! command -v pg_ctl >/dev/null 2>&1; then
  echo "pg_ctl not found. Please install PostgreSQL server binaries first." >&2
  exit 1
fi

if [ ! -f "$DATA_DIR/PG_VERSION" ]; then
  initdb -D "$DATA_DIR" -U "$DB_USER" -A trust >/dev/null
  {
    echo "listen_addresses = '127.0.0.1'"
    echo "port = $PORT"
  } >> "$DATA_DIR/postgresql.conf"
fi

pg_ctl -D "$DATA_DIR" -l "$LOG_FILE" start >/dev/null

if command -v createdb >/dev/null 2>&1; then
  createdb -h 127.0.0.1 -p "$PORT" -U "$DB_USER" "$DB_NAME" >/dev/null 2>&1 || true
fi

echo "PostgreSQL started."
echo "Host: 127.0.0.1"
echo "Port: $PORT"
echo "User: $DB_USER"
echo "Database: $DB_NAME"
echo "URL: postgresql+psycopg://$DB_USER@127.0.0.1:$PORT/$DB_NAME"
