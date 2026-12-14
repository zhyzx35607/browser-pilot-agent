#!/usr/bin/env bash
set -euo pipefail

# Runs from any directory; requires uv, a synced "$TMPDIR/venv", and cached Chromium.
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_root="$(cd -- "$script_dir/.." && pwd -P)"
tmp_root="${TMPDIR:-/tmp}"
if [[ ! -d "$tmp_root" || ! -w "$tmp_root" ]]; then
  printf 'TMPDIR must be an existing writable directory: %s\n' "$tmp_root" >&2
  exit 2
fi
tmp_root="$(cd -- "$tmp_root" && pwd -P)"

export TMPDIR="$tmp_root"
export UV_PROJECT_ENVIRONMENT="$tmp_root/venv"
export UV_CACHE_DIR="$tmp_root/uv-cache"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-${HOME:-/root}/.cache/ms-playwright}"

cd -- "$project_root"
exec uv run --no-sync --project "$project_root" python "$script_dir/smoke_table_export.py"
