"""Local demonstration site for the browser-pilot CLI."""

from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs


PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Browser Pilot demo form</title>
  <style>
    body { font: 16px/1.5 system-ui, sans-serif; margin: 3rem auto; max-width: 42rem; padding: 0 1rem; }
    label { display: block; margin: 1rem 0; }
    input, textarea { box-sizing: border-box; display: block; margin-top: .3rem; padding: .5rem; width: 100%; }
    button { padding: .6rem 1rem; }
  </style>
</head>
<body>
  <main>
    <h1>Project request</h1>
    <p>Use this local form to see a repeatable browser task run from start to finish.</p>
    <form action="/submit" method="post">
      <section id="step-one">
        <h2>Contact details</h2>
        <label>Name <input name="name" autocomplete="name" required></label>
        <label>Email <input name="email" type="email" autocomplete="email" required></label>
        <button id="continue" type="button">Continue</button>
      </section>
      <section id="step-two" hidden>
        <h2>Project details</h2>
        <label>Project <input name="project" required></label>
        <label>Details <textarea name="details" rows="4" required></textarea></label>
        <button type="submit">Send request</button>
      </section>
    </form>
  </main>
  <script>
    document.querySelector('#continue').addEventListener('click', () => {
      const contactFields = document.querySelectorAll('#step-one input');
      if (![...contactFields].every((field) => field.reportValidity())) return;
      document.querySelector('#step-one').hidden = true;
      document.querySelector('#step-two').hidden = false;
    });
  </script>
</body>
</html>
"""


def run_demo(headed: bool = False, out: str | Path = "results") -> dict:
    """Run the included multi-step form recipe against a local demo site."""
    from .runner import run_recipe

    output_dir = Path(out) / "demo"
    output_dir.mkdir(parents=True, exist_ok=True)
    submission_path = output_dir / "form-submission.json"

    class DemoHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path not in ("/", "/favicon.ico"):
                self.send_error(404)
                return
            body = PAGE.encode("utf-8") if self.path == "/" else b""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            if self.path != "/submit":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            fields = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)
            submission = {key: values[-1] if values else "" for key, values in fields.items()}
            submission_path.write_text(json.dumps(submission, indent=2) + "\n", encoding="utf-8")
            details = html.escape(submission.get("project", ""))
            body = (
                "<!doctype html><html lang='en'><meta charset='utf-8'>"
                "<title>Request received</title><main>"
                "<h1 id='confirmation'>Request received</h1>"
                f"<p>Thanks. We received the request for {details}.</p>"
                "</main></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), DemoHandler)
    server.daemon_threads = True
    server_thread = Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    recipe_path = Path(__file__).resolve().parent.parent / "recipes" / "local-form.yaml"
    url = f"http://127.0.0.1:{server.server_port}/"
    try:
        result = run_recipe(recipe_path, url=url, out=output_dir, headed=headed)
        if not submission_path.is_file():
            raise RuntimeError("The local form did not reach the demo server")
        artifacts = [*result.get("artifacts", []), str(submission_path)]
        recipe_report = result.get("report")
        if recipe_report:
            artifacts.append(str(recipe_report))
        screenshots = [Path(item).name for item in artifacts if Path(item).suffix.lower() == ".png"]
        report_path = output_dir / "demo-report.md"
        screenshot_names = ", ".join(f"`{name}`" for name in screenshots) or "see the recipe output"
        recipe_report_name = Path(recipe_report).name if recipe_report else "see the recipe output"
        report_path.write_text(
            "# Browser Pilot demo\n\n"
            "The local form accepted the synthetic submission and returned its confirmation page.\n\n"
            f"- Server receipt: `{submission_path.name}`\n"
            f"- Screenshots: {screenshot_names}\n"
            f"- Recipe report: `{recipe_report_name}`\n",
            encoding="utf-8",
        )
        artifacts.append(str(report_path))
        return {
            "recipe": result["recipe"],
            "report": str(recipe_report or report_path),
            "artifacts": sorted(set(artifacts)),
        }
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2)
