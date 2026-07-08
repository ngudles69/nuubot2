#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

args=("$@")
if [[ $# -ge 2 && "$1" == "-f" ]]; then
  file="$2"
  shift 2
  [[ "$file" = /* || ! -e "$PWD/$file" ]] || file="$PWD/$file"
  args=(create "$file" "$@")
elif [[ $# -ge 2 && "$1" == "create" ]]; then
  file="$2"
  shift 2
  [[ "$file" = /* || ! -e "$PWD/$file" ]] || file="$PWD/$file"
  args=(create "$file" "$@")
fi

cd "$root"
export GRIDSIM_TEMPLATE_DIR="$root/workspace/research/gridsim/templates"
export GRIDSIM_RESULT_ROOT="$root/workspace/research/gridsim"
export GRIDSIM_DB_PATH="$root/workspace/research/gridsim/gridsim.db"
export GRIDSIM_SWEEP_CONFIG_ROOT="$root/workspace/research/gridsim/sweeps"
export GRIDSIM_SWEEPRUN_ROOT="$root/workspace/research/gridsim/sweepruns"
export GRIDSIM_SWEEP_DB_PATH="$root/workspace/research/gridsim/sweeps.db"
exec uv run python -m research.gridsim.gridsim "${args[@]}"
