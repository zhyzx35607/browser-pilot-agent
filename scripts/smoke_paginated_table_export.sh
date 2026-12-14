#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_root="$(cd -- "$script_dir/.." && pwd -P)"
tmp_root="${TMPDIR:-/tmp}"
if [[ ! -d "$tmp_root" || ! -w "$tmp_root" ]]; then
  printf 'TMPDIR must be an existing writable directory: %s\n' "$tmp_root" >&2
  exit 2
fi
tmp_root="$(cd -- "$tmp_root" && pwd -P)"

command -v uv >/dev/null || {
  printf 'uv is required to run this smoke test.\n' >&2
  exit 2
}

export TMPDIR="$tmp_root"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$tmp_root/uv-cache}"
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$tmp_root/venv}"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-${HOME:-/root}/.cache/ms-playwright}"

uv sync --extra dev --project "$project_root"
exec uv run --no-sync --project "$project_root" python \
  "$script_dir/smoke_paginated_table_export.py" \
  --artifacts "$tmp_root/paginated-table-export-evidence"
