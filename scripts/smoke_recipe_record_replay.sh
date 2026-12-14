#!/usr/bin/env bash
set -Eeuo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_root="$(cd -- "$script_dir/.." && pwd -P)"
tmp_root="${TMPDIR:-/tmp}"
if [[ ! -d "$tmp_root" || ! -w "$tmp_root" ]]; then
  printf 'TMPDIR must be an existing writable directory: %s\n' "$tmp_root" >&2
  exit 2
fi
tmp_root="$(cd -- "$tmp_root" && pwd -P)"

python_name="${PYTHON:-python3}"
if ! command -v "$python_name" >/dev/null 2>&1; then
  printf 'Python executable not found: %s\n' "$python_name" >&2
  exit 2
fi
python_bin="$(command -v "$python_name")"

export TMPDIR="$tmp_root"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-${HOME:-/root}/.cache/ms-playwright}"
if [[ ! -d "$PLAYWRIGHT_BROWSERS_PATH" ]]; then
  printf 'Playwright browser cache not found: %s\n' "$PLAYWRIGHT_BROWSERS_PATH" >&2
  exit 2
fi
if ! "$python_bin" -c 'import playwright, yaml, PIL' >/dev/null 2>&1; then
  printf 'Python must provide Playwright, PyYAML, and Pillow; no packages were installed.\n' >&2
  exit 2
fi
if ! "$python_bin" - <<'PY' >/dev/null 2>&1
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    if not Path(playwright.chromium.executable_path).is_file():
        raise SystemExit(1)
PY
then
  printf 'Cached Playwright Chromium is unavailable; no browser was installed.\n' >&2
  exit 2
fi

launcher_dir="$(mktemp -d "$tmp_root/browser-pilot-smoke-launcher.XXXXXX")"
trap 'rm -rf -- "$launcher_dir"' EXIT
cat > "$launcher_dir/browser-pilot" <<'SH'
#!/usr/bin/env bash
set -Eeuo pipefail
exec "$BROWSER_PILOT_SMOKE_PYTHON" -m browser_pilot.cli "$@"
SH
chmod +x "$launcher_dir/browser-pilot"
export BROWSER_PILOT_SMOKE_PYTHON="$python_bin"
export PATH="$launcher_dir:$PATH"

cd -- "$project_root"
printf '[1/3] Checking real CLI recording and replay against a local form.\n'
if [[ -n "${DISPLAY:-}" ]]; then
  "$python_bin" "$script_dir/smoke_action_recorder.py"
else
  if ! command -v xdotool >/dev/null 2>&1 || ! command -v xvfb-run >/dev/null 2>&1; then
    printf 'A display or both xdotool and xvfb-run are required for real keyboard recording.\n' >&2
    exit 2
  fi
  xvfb-run -a "$python_bin" "$script_dir/smoke_action_recorder.py"
fi
printf '[2/3] Checking replay submission JSON and screenshot artifacts.\n'
"$python_bin" "$script_dir/smoke_recipe_replay.py"
printf '[3/3] Checking failure details, exit code, and failure screenshot.\n'
"$python_bin" "$script_dir/smoke_recipe_failure_scene.py"
printf 'Recipe record/replay smoke checks passed.\n'
