# Fill and review a web form

This local example demonstrates labeled text fields, a select, a checkbox, a radio group, and a text area. Its small server establishes an authenticated demo cookie at `/session/start` and reports the number of real form submissions at `/status.json`.

Install Browser Pilot and Chromium from the repository root.

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync
uv run playwright install chromium
```

Start the local form server in one terminal.

```sh
python3 examples/form_fill/server.py
```

In another terminal, choose one persistent profile path and use it for both commands. The inspect command visits the demo session-start URL, saves its cookie in that profile, lists visible fields, and writes an editable template.

```sh
form_profile="${TMPDIR:-/tmp}/browser-pilot-form-fill-profile"
uv run browser-pilot inspect-form http://127.0.0.1:8765/session/start \
  --output "${TMPDIR:-/tmp}/form-values.json" --profile "$form_profile" --headed
```

Open the generated JSON to edit the values, or use the ready-to-fill values in `examples/form_fill/sample.json`. The template uses visible labels as keys. Review any unmatched or ambiguous label choices before continuing.

Fill the example and keep the headed browser open for review.

```sh
uv run browser-pilot fill-form http://127.0.0.1:8765/ \
  --values examples/form_fill/sample.json --review --profile "$form_profile"
```

The page should show that the authenticated demo session was reused and that the submission count is `0`. Review the values in Chromium, then press Enter in the terminal to close it. The command never clicks the form's **Send request** button. Check the server counter from another terminal.

```sh
curl -s http://127.0.0.1:8765/status.json
```

It returns `{"submission_count": 0}` until a person submits the form. The counter lives in the server process and resets when the server stops.

For a site that already has a signed-in session, use the same persistent Chromium profile for inspection and filling. Set `BROWSER_PILOT_PROFILE` to that profile path, or pass the same `--profile` value to both commands. Browser Pilot reuses cookies and storage in that profile across commands. Keep credentials out of values JSON files.
