#!/usr/bin/env python3
"""Run the checked-in article recipe and extract command against local Chromium."""

from __future__ import annotations

import html
import json
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "recipes" / "extract-article.yaml"
RECIPE_NAME = "smoke-extract-article"
TITLE = "配方恢复烟测：本地文章标题"
BODY = "真实 Chromium 必须完整读取并提取这段本地中文正文。"
ARTICLE_PATH = "/article?recovery=1"
EXPECTED_ROW = {"title": TITLE, "body": BODY}


class ArticleHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/article":
            self.send_error(404)
            return

        source_url = f"http://127.0.0.1:{self.server.server_port}{self.path}"
        page = f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{html.escape(TITLE)}</title></head>
<body>
  <main>
    <h1>{html.escape(TITLE)}</h1>
    <article>{html.escape(BODY)}</article>
    <table id="article-record">
      <thead><tr><th>标题</th><th>正文</th><th>来源</th></tr></thead>
      <tbody><tr>
        <td class="title">{html.escape(TITLE)}</td>
        <td class="body">{html.escape(BODY)}</td>
        <td class="source"><a href="{html.escape(source_url, quote=True)}">{html.escape(source_url)}</a></td>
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


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def run_cli(*arguments: str) -> str:
    command = [sys.executable, "-m", "browser_pilot.cli", *arguments]
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    if result.returncode:
        raise RuntimeError(
            f"命令失败（退出码 {result.returncode}）：{' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    print(f"通过正式 CLI：{' '.join(command[3:])}")
    return result.stdout


def require_cli_output(output: str, phase: str, *expected: str) -> None:
    missing = [text for text in expected if text not in output]
    require(
        not missing,
        f"{phase} CLI 输出缺少 {missing!r}：\n{output}",
    )


def validate_output(
    output_file: Path,
    screenshot_file: Path,
    report_file: Path,
    page_url: str,
) -> list[dict[str, str]]:
    require(output_file.is_file(), f"CLI 未写入提取结果：{output_file}")
    rows = json.loads(output_file.read_text(encoding="utf-8"))
    expected_rows = [{**EXPECTED_ROW, "source_url": page_url}]
    require(rows == expected_rows, f"提取内容不符：{rows!r}")

    require(screenshot_file.is_file(), f"CLI 未写入截图：{screenshot_file}")
    require(
        screenshot_file.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"),
        f"截图不是有效 PNG 文件：{screenshot_file}",
    )
    require(report_file.is_file(), f"CLI 未写入报告：{report_file}")
    report = report_file.read_text(encoding="utf-8")
    require(
        "article: 1 rows extracted" in report,
        f"报告缺少预期的提取统计：{report_file}",
    )
    require(
        screenshot_file.name in report,
        f"报告未引用生成的截图：{report_file}",
    )
    return rows


def main() -> int:
    require(RECIPE.is_file(), f"仓库中的提取配方不存在：{RECIPE}")
    with tempfile.TemporaryDirectory(prefix="browser-pilot-recipe-extract-") as temp:
        output_dir = Path(temp)
        profile_dir = output_dir / "profile"
        recipe_run_dir = output_dir / "recipe-run"
        profile_dir.mkdir()
        recipe_run_dir.mkdir()

        with serve_article() as page_url:
            create_output = run_cli(
                "recipe",
                "create",
                RECIPE_NAME,
                "--file",
                str(RECIPE),
                "--profile",
                str(profile_dir),
            )
            require_cli_output(
                create_output,
                "recipe create",
                f"已创建任务配方：{RECIPE_NAME}",
            )
            recipe_file = profile_dir / "recipes" / f"{RECIPE_NAME}.yaml"
            require(recipe_file.is_file(), f"CLI 未保存命名配方：{recipe_file}")

            recipe_run_export = output_dir / "recipe-run.json"
            recipe_run_output = run_cli(
                "recipe",
                "run",
                RECIPE_NAME,
                "--url",
                page_url,
                "--out",
                str(recipe_run_dir),
                "--export",
                str(recipe_run_export),
                "--profile",
                str(profile_dir),
            )
            require_cli_output(
                recipe_run_output,
                "recipe run",
                "状态：成功",
                "提取数量：1 行",
                "提取结果：",
                TITLE,
                BODY,
            )
            recipe_run_rows = validate_output(
                recipe_run_export,
                recipe_run_dir / "article-final.png",
                recipe_run_dir / "report.md",
                page_url,
            )

            extract_export = output_dir / "extract.json"
            extract_output = run_cli(
                "extract",
                str(RECIPE),
                "--url",
                page_url,
                "--out",
                str(extract_export),
                "--profile",
                str(profile_dir),
            )
            require_cli_output(
                extract_output,
                "extract",
                "状态：成功",
                "提取数量：1 行",
                "已完成配方 article",
                "从 article 提取 1 行",
            )
            extract_rows = validate_output(
                extract_export,
                output_dir / "extract.png",
                output_dir / "extract.report.md",
                page_url,
            )

        require(
            recipe_run_rows == extract_rows,
            "recipe run 与 extract 的导出结果不一致",
        )
    print("recipe run 与 extract 均已核对内容、截图和 Markdown 报告。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        raise SystemExit(f"烟测失败：{error}") from None
