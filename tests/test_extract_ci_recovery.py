import html
import json
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit

import yaml
import scripts.smoke_extract_ci_recovery as extract_smoke
from scripts.smoke_extract_ci_recovery import resolve_cli, sanitize_log_text


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARTICLE_TITLE = "CI recovery fixture article"
ARTICLE_BODY = "A local article body used to verify browser extraction."
DEFERRED_TITLE = "Lazy-loaded article row"
DEFERRED_BODY = "The second row appears after the page scrolls."
ARTICLE_PATH = "/article?fixture=ci-recovery"


class ArticleHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/article":
            self.send_error(404)
            return

        source_url = f"http://127.0.0.1:{self.server.server_port}{self.path}"
        deferred_row = (
            "<tr>"
            f'<td class="title">{html.escape(DEFERRED_TITLE)}</td>'
            f'<td class="body">{html.escape(DEFERRED_BODY)}</td>'
            '<td class="source"><a href="'
            f'{html.escape(source_url, quote=True)}">{html.escape(source_url)}</a></td>'
            "</tr>"
        )
        page = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>{html.escape(ARTICLE_TITLE)}</title>
  <style>#viewport {{ height: 50px; overflow-y: auto; }} #article-record td {{ height: 80px; }}</style>
</head>
<body>
  <div id="viewport"><table id="article-record"><tbody><tr>
    <td class="title">{html.escape(ARTICLE_TITLE)}</td>
    <td class="body">{html.escape(ARTICLE_BODY)}</td>
    <td class="source"><a href="{html.escape(source_url, quote=True)}">{html.escape(source_url)}</a>
    </td>
  </tr></tbody></table></div>
  <script>
    let loaded = false;
    document.querySelector("#viewport").addEventListener("scroll", () => {{
      if (loaded) return;
      loaded = true;
      window.requestAnimationFrame(() => {{
        document.querySelector("#article-record tbody").insertAdjacentHTML(
          "beforeend", {json.dumps(deferred_row)}
        );
      }});
    }});
  </script>
</body>
</html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


@contextmanager
def serve_article() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), ArticleHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}{ARTICLE_PATH}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError("本地文章样例服务线程未能停止")


def test_extract_and_recipe_replay_export_article_content(
    tmp_path: Path,
) -> None:
    recipe_path = PROJECT_ROOT / "recipes" / "extract-article.yaml"
    recipe = yaml.safe_load(recipe_path.read_text(encoding="utf-8"))
    recipe["steps"][1]["extract-table"]["lazy_load"] = {
        "scroll": True,
        "scroll_selector": "#viewport",
        "wait_ms": 200,
        "max_scrolls": 4,
    }
    lazy_recipe_path = tmp_path / "extract-article-lazy.yaml"
    lazy_recipe_path.write_text(
        yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )

    with serve_article() as article_url:
        expected_rows = [
            {
                "title": ARTICLE_TITLE,
                "body": ARTICLE_BODY,
                "source_url": article_url,
            },
            {
                "title": DEFERRED_TITLE,
                "body": DEFERRED_BODY,
                "source_url": article_url,
            },
        ]
        profile = tmp_path / "profile"
        recipe_export = tmp_path / "recipe-replay.json"
        recipe_artifacts = tmp_path / "recipe-artifacts"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "recipe",
                "replay",
                str(lazy_recipe_path),
                "--url",
                article_url,
                "--out",
                str(recipe_artifacts),
                "--export",
                str(recipe_export),
                "--profile",
                str(profile),
            ],
            cwd=PROJECT_ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert json.loads(recipe_export.read_text(encoding="utf-8")) == expected_rows

        extract_export = tmp_path / "extract.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "extract",
                str(lazy_recipe_path),
                "--url",
                article_url,
                "--out",
                str(extract_export),
                "--profile",
                str(profile),
            ],
            cwd=PROJECT_ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert json.loads(extract_export.read_text(encoding="utf-8")) == expected_rows


def test_ci_smoke_log_redaction_hides_overlapping_paths_and_urls() -> None:
    private_root = "/private/workspace"
    private_profile = f"{private_root}/profile"
    private_url = "http://127.0.0.1:43210/article?fixture=ci-recovery"

    sanitized = sanitize_log_text(
        f"{private_root} {private_profile} {private_url}",
        [private_root, private_profile, private_url, ""],
    )

    assert sanitized == "<已隐藏> <已隐藏> <已隐藏>"


def test_ci_smoke_requires_an_installed_browser_pilot_cli(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(extract_smoke.sys, "executable", str(tmp_path / "python"))
    monkeypatch.setattr(extract_smoke.shutil, "which", lambda command: None)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)

    try:
        resolve_cli()
    except RuntimeError as exc:
        assert "未找到已安装的 browser-pilot 命令" in str(exc)
    else:
        raise AssertionError("烟测不应退回到 Python 模块入口")
