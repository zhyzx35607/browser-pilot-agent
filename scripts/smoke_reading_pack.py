"""Run the read-pack CLI against its local article site and verify offline files."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "examples" / "reading_pack"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def _run_cli(*arguments: str, expected_status: int = 0) -> subprocess.CompletedProcess[str]:
    output_index = arguments.index("--out") + 1
    output_path = Path(arguments[output_index])
    profile_path = output_path.parent / f"{output_path.name}-profile"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from browser_pilot.cli import main; raise SystemExit(main())",
            "read-pack",
            *arguments,
            "--profile",
            str(profile_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != expected_status:
        raise RuntimeError(result.stdout + result.stderr)
    return result


def _verify_offline(output: Path) -> None:
    blocked_requests: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()

        def block_network(route) -> None:
            request_url = route.request.url
            if request_url.startswith(("http://", "https://")):
                blocked_requests.append(request_url)
                route.abort()
            else:
                route.continue_()

        page.route("**/*", block_network)
        page.goto((output / "index.html").as_uri())
        assert page.locator(".entry").count() == 2
        assert page.locator("nav").count() == 0
        article_paths = page.locator(".entry h2 a").evaluate_all(
            "links => links.map(link => link.getAttribute('href'))"
        )
        for article_path in article_paths:
            page.goto((output / article_path).as_uri())
            body_text = page.locator("body").inner_text()
            assert "文章目录" not in body_text
            assert page.locator("main p").count() >= 3
            images = page.locator("main img").all()
            assert images
            for image in images:
                assert image.get_attribute("src", timeout=5_000).startswith("../images/")
                assert image.evaluate("element => element.complete && element.naturalWidth > 0")
        browser.close()
    assert not blocked_requests, f"离线页面尝试访问网络：{blocked_requests}"


def main() -> int:
    articles = [
        "http://127.0.0.1:{port}/articles/quiet-garden.html",
        "http://127.0.0.1:{port}/articles/field-notes.html",
    ]
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        lambda *args, **kwargs: QuietHandler(*args, directory=str(SITE), **kwargs),
    )
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    urls = [article.format(port=server.server_port) for article in articles]
    server_stopped = False
    try:
        with tempfile.TemporaryDirectory(prefix="browser-pilot-reading-pack-") as temp_dir:
            temp_path = Path(temp_dir)
            output = temp_path / "explicit"
            _run_cli(*urls, "--selector", "article.post", "--out", str(output))
            markdown_files = sorted((output / "markdown").glob("*.md"))
            assert len(markdown_files) == 2
            for markdown_file in markdown_files:
                markdown = markdown_file.read_text(encoding="utf-8")
                assert markdown.startswith("# 一座安静的阳台花园\n") or markdown.startswith(
                    "# 雨后步道的四种声音\n"
                )
                assert "原网址：http://127.0.0.1:" in markdown
                assert "采集时间：" in markdown
                assert "![" in markdown
                assert "文章目录" not in markdown
                for image_path in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", markdown):
                    assert (markdown_file.parent / image_path).is_file()

            urls_file = temp_path / "urls.txt"
            urls_file.write_text(urls[0] + "\n", encoding="utf-8")
            auto_output = temp_path / "automatic"
            _run_cli("--urls-file", str(urls_file), "--out", str(auto_output))
            auto_markdown = list((auto_output / "markdown").glob("*.md"))
            assert len(auto_markdown) == 1
            auto_content = auto_markdown[0].read_text(encoding="utf-8")
            assert auto_content.startswith("# 一座安静的阳台花园\n")
            assert "文章目录" not in auto_content
            assert "![" in auto_content

            failed_output = temp_path / "failed"
            failed_url = f"http://127.0.0.1:{server.server_port}/missing.html"
            failed_run = _run_cli(
                failed_url, "--out", str(failed_output), expected_status=1
            )
            assert "采集失败" in failed_run.stderr
            failure_index = (failed_output / "index.html").read_text(encoding="utf-8")
            assert "HTTP 404" in failure_index
            assert failed_url in failure_index

            server.shutdown()
            server.server_close()
            server_thread.join()
            server_stopped = True
            _verify_offline(output)
    finally:
        if not server_stopped:
            server.shutdown()
            server.server_close()
            server_thread.join()

    print("离线阅读包烟测通过：正文、导航过滤、Markdown、图片和断网阅读均已验证。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
