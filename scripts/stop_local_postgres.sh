#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="${PROJECT_ROOT:-/mnt/nvme/projects/DataCenter}"
DATA_DIR="${DATA_DIR:-$PROJECT_ROOT/data/artifacts/postgres_local/data}"

if ! command -v pg_ctl >/dev/null 2>&1; then
  echo "pg_ctl not found." >&2
  exit 1
fi

pg_ctl -D "$DATA_DIR" stop >/dev/null
echo "PostgreSQL stopped."
