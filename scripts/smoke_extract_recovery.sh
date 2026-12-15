#!/usr/bin/env bash
set -euo pipefail

# Syncs project dependencies and reuses an already-installed Chromium.
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project_root="$(cd -- "$script_dir/.." && pwd -P)"
tmp_root="${TMPDIR:-/tmp}"
if [[ ! -d "$tmp_root" || ! -w "$tmp_root" ]]; then
  printf 'TMPDIR must be an existing writable directory: %s\n' "$tmp_root" >&2
  exit 2
fi
tmp_root="$(cd -- "$tmp_root" && pwd -P)"
browser_cache="${PLAYWRIGHT_BROWSERS_PATH:-${HOME:-/root}/.cache/ms-playwright}"

command -v uv >/dev/null || {
  printf 'uv is required to run this smoke test.\n' >&2
  exit 2
}

export TMPDIR="$tmp_root"
export UV_CACHE_DIR="$tmp_root/uv-cache"
export UV_PROJECT_ENVIRONMENT="$tmp_root/venv"
export HOME="$tmp_root/home"
export PLAYWRIGHT_BROWSERS_PATH="$browser_cache"
mkdir -p -- "$HOME"

uv sync --extra dev --project "$project_root"

work_dir="$(mktemp -d "$tmp_root/browser-pilot-extract-recovery.XXXXXX")"
server_pid=""
cleanup() {
  if [[ -n "$server_pid" ]]; then
    kill "$server_pid" 2>/dev/null || true
    wait "$server_pid" 2>/dev/null || true
  fi
  rm -rf -- "$work_dir"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ -n "${SMOKE_EXTRACT_RECOVERY_OUT_DIR:-}" ]]; then
  output_dir="$SMOKE_EXTRACT_RECOVERY_OUT_DIR"
  if [[ "$output_dir" != /* ]]; then
    output_dir="$project_root/$output_dir"
  fi
  mkdir -p -- "$output_dir"
else
  output_dir="$(mktemp -d "$tmp_root/browser-pilot-extract-recovery-output.XXXXXX")"
fi
output_file="$output_dir/extracted.json"

port_file="$work_dir/http.port"
server_file="$work_dir/http_server.py"
server_log="$work_dir/http_server.log"
title='CI 恢复烟测：本地文章标题'
body='用于验证 browser-pilot extract 的恢复正文；这段中文内容必须完整保存。'

cat >"$server_file" <<'PY'
from __future__ import annotations

import html
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


title, body, port_file = sys.argv[1:]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/article":
            self.send_error(404)
            return

        source_url = f"http://127.0.0.1:{self.server.server_port}{self.path}"
        safe_source_url = html.escape(source_url, quote=True)
        page = f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{html.escape(title)}</title></head>
<body>
  <main>
    <h1>{html.escape(title)}</h1>
    <article>{html.escape(body)}</article>
    <table id="article-record">
      <thead><tr><th>标题</th><th>正文</th><th>来源网址</th></tr></thead>
      <tbody><tr>
        <td class="title">{html.escape(title)}</td>
        <td class="body">{html.escape(body)}</td>
        <td class="source"><a href="{safe_source_url}">{html.escape(source_url)}</a></td>
      </tr></tbody>
    </table>
  </main>
</body>
</html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, format: str, *args: object) -> None:
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
Path(port_file).write_text(str(server.server_address[1]), encoding="ascii")
server.serve_forever()
PY

python_bin="$(uv run --offline --no-sync --project "$project_root" python -c 'import sys; print(sys.executable)')"
"$python_bin" "$server_file" "$title" "$body" "$port_file" >"$server_log" 2>&1 &
server_pid=$!

for _ in {1..100}; do
  if [[ -s "$port_file" ]]; then
    break
  fi
  if ! kill -0 "$server_pid" 2>/dev/null; then
    cat "$server_log" >&2
    printf 'Local HTTP fixture server failed to start.\n' >&2
    exit 1
  fi
  sleep 0.1
done
if [[ ! -s "$port_file" ]]; then
  cat "$server_log" >&2
  printf 'Timed out waiting for local HTTP fixture server.\n' >&2
  exit 1
fi

site_url="http://127.0.0.1:$(<"$port_file")/article?recovery=1"
if ! "$python_bin" -c 'from urllib.request import urlopen; urlopen(__import__("sys").argv[1], timeout=2).read()' "$site_url" >/dev/null; then
  printf 'Local HTTP fixture did not respond: %s\n' "$site_url" >&2
  exit 1
fi

uv run --offline --no-sync --project "$project_root" browser-pilot extract \
  "$project_root/recipes/extract-article.yaml" \
  --url "$site_url" \
  --out "$output_file"

"$python_bin" - "$output_file" "$title" "$body" "$site_url" <<'PY'
import json
import sys
from pathlib import Path

output_path = Path(sys.argv[1])
expected = {
    "title": sys.argv[2],
    "body": sys.argv[3],
    "source_url": sys.argv[4],
}
rows = json.loads(output_path.read_text(encoding="utf-8"))
if len(rows) != 1:
    raise SystemExit(f"Expected one extracted row; got {len(rows)}: {rows!r}")
for key, value in expected.items():
    if rows[0].get(key) != value:
        raise SystemExit(
            f"Extracted {key!r} mismatch: expected {value!r}, got {rows[0].get(key)!r}"
        )
print(f"Verified title, body, and source URL in {output_path}")
PY
