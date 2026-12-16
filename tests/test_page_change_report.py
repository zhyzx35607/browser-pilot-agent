from __future__ import annotations

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_run_cli_writes_before_and_after_page_change_report(tmp_path: Path) -> None:
    html = b"""<!doctype html>
<html><head><title>Before title</title></head><body>
  <h1>Before heading</h1>
  <p>Original visible text.</p>
  <button id="change">Change page</button>
  <script>
    document.querySelector('#change').addEventListener('click', () => {
      document.title = 'After title';
      document.querySelector('h1').textContent = 'After heading';
      document.querySelector('p').textContent = 'Updated visible text.';
    });
  </script>
</body></html>"""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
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
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        recipe = tmp_path / "page-change.yaml"
        recipe.write_text(
            "name: page-change-test\n"
            "steps:\n"
            "  - navigate:\n"
            '      url: "{{url}}"\n'
            "  - click:\n"
            '      selector: "#change"\n',
            encoding="utf-8",
        )
        report_dir = tmp_path / "page-change-report"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "run",
                str(recipe),
                "--url",
                url,
                "--out",
                str(tmp_path / "results"),
                "--page-change-report-dir",
                str(report_dir),
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=120,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    report = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    before = report["before"]
    after = report["after"]
    assert before["title"] == "Before title"
    assert "Before heading" in before["text_summary"]
    assert "Original visible text." in before["text_summary"]
    assert after["title"] == "After title"
    assert "After heading" in after["text_summary"]
    assert "Updated visible text." in after["text_summary"]

    for state, filename in ((before, "before.png"), (after, "after.png")):
        screenshot = report_dir / filename
        assert state["screenshot"] == filename
        assert screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "Before title" in markdown
    assert "After title" in markdown
    assert "Original visible text." in markdown
    assert "Updated visible text." in markdown
