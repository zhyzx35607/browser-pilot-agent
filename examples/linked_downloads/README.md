# Linked download example

Run `python examples/linked_downloads/server.py` and open `http://127.0.0.1:8765/`.
The page includes direct PDF and CSV links, an attachment protected by a browser
session cookie, two different files both named `report.csv`, and a broken PDF link.
Sign in with `demo` / `download` before downloading the protected report.

Run `uv run python scripts/smoke-linked-downloads.py` for the real Chromium and CLI smoke.
It signs in once, saves browser state under the CLI's `--profile` directory, then
reuses that state to fetch the protected attachment. Without `--profile`, the
command shares the Chromium profile used by page watches; `BROWSER_PILOT_PROFILE`
selects a different shared profile.
