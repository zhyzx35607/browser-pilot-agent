import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs

from browser_pilot.form_fill import run_form_fill

PAGE = """<!doctype html>
<html><body>
  <form action="/submit" method="post">
    <label>Name <input name="name" required></label>
    <label>Email <input name="email" type="email" required></label>
    <label>Department
      <select name="department"><option value="support">Support</option>
      <option value="engineering">Engineering</option></select>
    </label>
    <input aria-label="Role" name="role">
    <button type="submit">Send</button>
  </form>
</body></html>
"""


def test_json_and_csv_fill_visible_fields_and_capture_before_submit(tmp_path: Path) -> None:
    submissions: list[dict[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            fields = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
            submissions.append({key: values[-1] for key, values in fields.items()})
            body = b"<h1>Received</h1>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/"
    try:
        json_path = tmp_path / "record.json"
        json_path.write_text(
            json.dumps(
                {
                    "name": "Jordan Lee",
                    "Email": "jordan@example.test",
                    "Department": "engineering",
                    "Role": "Engineer",
                    "Unknown field": "ignored",
                }
            ),
            encoding="utf-8",
        )
        review: list[dict] = []
        json_result = run_form_fill(
            json_path,
            url,
            tmp_path / "json-output",
            submit=True,
            pause=False,
            on_review=review.append,
        )

        assert json_result["matched"] == {
            "name": "Name",
            "Email": "Email",
            "Department": "Department",
            "Role": "Role",
        }
        assert json_result["unmatched"] == ["Unknown field"]
        assert json_result["submitted"] is True
        assert review[0]["submitted"] is False
        assert Path(json_result["screenshot"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert submissions == [
            {
                "name": "Jordan Lee",
                "email": "jordan@example.test",
                "department": "engineering",
                "role": "Engineer",
            }
        ]

        csv_path = tmp_path / "record.csv"
        csv_path.write_text(
            "Name,Email,Department,Role\nCasey Park,casey@example.test,support,Designer\n",
            encoding="utf-8",
        )
        csv_result = run_form_fill(
            csv_path, url, tmp_path / "csv-output", pause=False
        )
        assert csv_result["matched"] == {
            "Name": "Name",
            "Email": "Email",
            "Department": "Department",
            "Role": "Role",
        }
        assert csv_result["values"]["Role"] == "Designer"
        assert csv_result["unmatched"] == []
        assert csv_result["submitted"] is False
        assert Path(csv_result["screenshot"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert len(submissions) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
