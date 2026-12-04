import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from browser_pilot.form_fill import run_reviewable_form_fill


PAGE = """<!doctype html>
<html><body><form action="/submit" method="post">
  <label>Full name <input type="text" name="full_name"></label>
  <label>Details <textarea name="details"></textarea></label>
  <label>Project type <select name="project_type">
    <option value="">Choose one</option>
    <option value="research">Research</option>
    <option value="operations">Operations</option>
  </select></label>
  <label><input type="checkbox" name="updates" checked> Send updates</label>
  <fieldset><legend>Priority</legend>
    <label><input type="radio" name="priority" value="standard"> Standard</label>
    <label><input type="radio" name="priority" value="urgent"> Urgent</label>
  </fieldset>
  <label>Contact <input type="text" name="primary_contact"></label>
  <label>Contact <input type="text" name="secondary_contact"></label>
  <label>Role <input type="text" name="role"></label>
  <button type="submit">Submit</button>
</form>
<form><fieldset><legend>Separate priority</legend>
  <label><input type="radio" name="priority" value="low"> Low</label>
</fieldset></form>
</body></html>"""


def test_reviewable_fill_maps_controls_and_resolves_fields(tmp_path: Path) -> None:
    submissions: list[bytes] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            submissions.append(self.rfile.read(length))
            self.send_response(204)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/"
    try:
        values_path = tmp_path / "values.json"
        values_path.write_text(
            json.dumps(
                {
                    "Full name": "Ada Lovelace",
                    "Details": "Review before sending.",
                    "Project type": "Operations",
                    "Send updates": False,
                    "Priority": "Urgent",
                    "Contact": "ada@example.test",
                    "Unlisted field": "Analyst",
                }
            ),
            encoding="utf-8",
        )
        plans: list[dict] = []
        selections: dict[str, list[str]] = {}

        def select_field(source: str, candidates: list[str]) -> str | None:
            selections[source] = candidates
            return {
                "Contact": "Contact [primary_contact]",
                "Unlisted field": "Role",
            }.get(source)

        result = run_reviewable_form_fill(
            url,
            values_path,
            tmp_path / "artifacts",
            headed=False,
            profile=tmp_path / "profile",
            pause=False,
            on_plan=plans.append,
            on_field_selection=select_field,
        )

        assert plans[0]["ambiguous"] == {
            "Contact": ["Contact [primary_contact]", "Contact [secondary_contact]"]
        }
        assert plans[0]["unmatched"] == ["Unlisted field"]
        assert selections == {
            "Contact": ["Contact [primary_contact]", "Contact [secondary_contact]"],
            "Unlisted field": [
                "Full name",
                "Details",
                "Project type",
                "Send updates",
                "Priority",
                "Contact [primary_contact]",
                "Contact [secondary_contact]",
                "Role",
                "Separate priority",
            ],
        }
        separate_group = next(
            field for field in result["fields"] if field["key"] == "Separate priority"
        )
        assert separate_group["options"] == [{"label": "Low", "value": "low"}]
        assert result["matched"]["Contact"] == "Contact [primary_contact]"
        assert result["matched"]["Unlisted field"] == "Role"
        assert result["unmatched"] == []
        assert result["ambiguous"] == {}
        assert result["filled"] == {
            "Full name": "Ada Lovelace",
            "Details": "Review before sending.",
            "Project type": "operations",
            "Send updates": False,
            "Priority": "urgent",
            "Contact [primary_contact]": "ada@example.test",
            "Role": "Analyst",
        }
        assert result["submitted"] is False
        assert submissions == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
