#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
db="$root/workspace/research/gridsim/sweeps.db"

if [[ ! -f "$db" ]]; then
  printf 'sweep database not found: %s\n' "$db" >&2
  exit 1
fi

exec sqlite3 "$db" "$@"
