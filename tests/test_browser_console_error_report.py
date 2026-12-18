from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from browser_pilot.browser_console_error_report import (
    _sanitize_text,
    _sanitize_url,
    run_browser_console_error_report,
)


def test_sanitize_masks_queries_and_sensitive_fields() -> None:
    sanitized = _sanitize_text(
        "URL https://example.test/path?account=account-secret&token=token-secret "
        "Authorization: Bearer header-secret"
    )

    assert "account=[已脱敏]" in sanitized
    assert "token=[已脱敏]" in sanitized
    assert "account-secret" not in sanitized
    assert "token-secret" not in sanitized
    assert "header-secret" not in sanitized
    assert _sanitize_url("https://example.test/?a=one&b=two#part") == (
        "https://example.test/?a=[已脱敏]&b=[已脱敏]#part"
    )


def test_run_report_collects_errors_and_redacts_sensitive_values(tmp_path: Path) -> None:
    html = b"""<!doctype html>
<html><head><title>Console error test</title></head><body>
<script>
  document.cookie = 'session=cookie-request-secret; path=/';
  console.error('console URL https://example.test/log?client=console-secret&empty=');
  console.error('Authorization: Bearer header-secret');
  fetch('/bad?api_key=http-secret', {headers: {
    Authorization: 'Bearer auth-request-secret',
    'X-Api-Key': 'api-key-request-secret'
  }});
  fetch('/drop?token=request-secret').catch(() => {});
  throw new Error('script URL https://example.test/fail?code=page-secret');
</script>
</body></html>"""

    observed_headers: list[tuple[str | None, str | None, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/bad"):
                observed_headers.append(
                    (
                        self.headers.get("Authorization"),
                        self.headers.get("Cookie"),
                        self.headers.get("X-Api-Key"),
                    )
                )
                body = b"upstream failure"
                self.send_response(503, "Service Unavailable")
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/drop"):
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    output = tmp_path / "nested" / "console-errors.md"
    try:
        result = run_browser_console_error_report(
            f"http://127.0.0.1:{server.server_port}/?route=source-secret",
            output,
            profile=tmp_path / "profile",
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    report = output.read_text(encoding="utf-8")
    assert result["output"] == output.resolve()
    assert result["report"] == output.resolve()
    assert len(result["console_errors"]) >= 1
    assert len(result["page_errors"]) >= 1
    assert result["counts"]["console"] >= 1
    assert result["counts"]["pageerror"] >= 1
    assert result["counts"]["http"] == 1
    assert result["counts"]["requestfailed"] >= 1
    assert "控制台错误" in report
    assert "页面脚本异常" in report
    assert "HTTP 失败响应" in report
    assert "网络请求失败" in report
    assert "client=[已脱敏]" in report
    assert "api_key=[已脱敏]" in report
    assert "token=[已脱敏]" in report
    assert "route=[已脱敏]" in report
    assert any(
        authorization == "Bearer auth-request-secret"
        and cookie is not None
        and "session=cookie-request-secret" in cookie
        and api_key == "api-key-request-secret"
        for authorization, cookie, api_key in observed_headers
    )
    assert "authorization: [已脱敏]" in report
    assert "cookie: [已脱敏]" in report
    assert "x-api-key: [已脱敏]" in report
    for secret in (
        "source-secret",
        "console-secret",
        "header-secret",
        "http-secret",
        "request-secret",
        "page-secret",
        "auth-request-secret",
        "cookie-request-secret",
        "api-key-request-secret",
    ):
        assert secret not in report


def test_report_requires_markdown_output(tmp_path: Path) -> None:
    try:
        run_browser_console_error_report(
            "http://example.test", tmp_path / "report.html", profile=tmp_path / "profile"
        )
    except ValueError as exc:
        assert ".md" in str(exc)
    else:
        raise AssertionError("non-Markdown output path was accepted")
