# Download collector example

Start the portal with `python examples/download_collector/server.py` and open
`http://127.0.0.1:8765/`. Sign in with `demo` / `download`; the browser's
persistent profile keeps that session for `browser-pilot downloads`.

The page includes direct and session-protected attachments, two different CSV
files with the same suggested name, a button that creates a browser download, and
a missing-file link for testing the manifest's failure row. Run
`python scripts/smoke-download-collector.py` to exercise the installed CLI in
real Chromium and compare saved bytes with the portal originals.
