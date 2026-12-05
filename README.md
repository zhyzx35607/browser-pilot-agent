# browser-pilot

Browser Pilot runs small, repeatable Playwright recipes. A recipe uses explicit selectors and values, so you can inspect each action and rerun it when needed.

## Quickstart

Install the project dependencies and Chromium once, then run the link collector against a page you can access.

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync
uv run playwright install chromium
uv run browser-pilot run recipes/collect-links.yaml --url https://example.com --out results/
```

The output directory contains extracted data, screenshots, and a readable run report. Extraction recipes can write CSV, JSON, or both formats.

## Fill a web form

Use a small JSON object or a CSV row to fill visible form controls by their labels or accessible names.

```sh
uv run browser-pilot form-fill https://example.com/request \
  --data request.json --out results --headed
```

The command lists matched fields and keys it could not match, saves a screenshot, and waits for review with the browser open. You can finish any remaining data entry and submit the page yourself. Add `--submit` only when you want Browser Pilot to submit the form after it captures the screenshot. JSON input must be an object. CSV input must contain a header and one data row.

## Download files from a page

`downloads` previews file links and saves selected files through your persistent Chromium session. Sign in once with `--headed`; later runs reuse that login for protected attachments:

```sh
uv run browser-pilot downloads https://example.com/reports --out downloads --preview
uv run browser-pilot downloads https://example.com/reports --out downloads --select 1,3
uv run browser-pilot downloads https://example.com/reports --out downloads --pattern '*invoice*.pdf'
```

The preview lists visible labels and URLs without creating files. Omit `--preview`, `--select`, and `--pattern` to choose numbered links interactively. A filename glob can match the suggested filename, visible label, or URL basename. The command saves each file under a distinct name and writes completed and failed attempts to `manifest.csv` in the output directory. Downloads share the persistent Chromium profile used by page watches and form commands; pass `--profile` or set `BROWSER_PILOT_PROFILE` to choose it. Short-lived login cookies are saved in `storage-state.json` under that profile with owner-only file permissions. With `--headed`, sign in or navigate in Chromium and press Enter to continue. The local authenticated portal and real-browser smoke are in `examples/download_collector/` and `scripts/smoke-download-collector.py`.

The earlier `download-links` command remains available with its `--name` and `--type` filters.

## Extract a table

Open a page in Chromium and pick a table interactively to create a reusable recipe:

```sh
browser-pilot edit https://example.com/products --out products_recipe.yaml --format csv
```

The picker previews detected tables and their rows and columns, then lets you choose columns and rename their output fields. The saved recipe keeps the table selector and any pagination and lazy-loading settings for later runs.

`examples/table_recipe.yaml` runs against a local HTML fixture. It follows a next-page control, scrolls to load rows, renames the source columns, skips the blank row, exports both CSV and JSON, and captures the final page. Run the smoke command with:

```sh
uv run browser-pilot extract examples/table_recipe.yaml --out /tmp/products.csv
```

The CSV contains four products with the columns `Product`, `Price`, and `SKU`. The JSON export contains the same rows. The run report records the number of rows extracted and skipped, and links to the screenshot of the last page. `--out` may end in `.csv` or `.json` to choose the export format and destination.

## Watch a page section

Save a visible section with a CSS selector, then check it later against the accepted baseline:

```sh
browser-pilot watch add notebook-price https://example.com/products --selector '.product-price'
browser-pilot watch list
browser-pilot watch check notebook-price
browser-pilot watch accept notebook-price
browser-pilot watch remove notebook-price
```

`watch add` prints an initial content preview. Checks report the accepted and current text with capture times, and write a self-contained HTML report under the Browser Pilot data directory; `--report` chooses another path and `--screenshot` embeds before/after captures. A changed result does not update the baseline. Use `watch accept` to do that after reviewing the report. Missing selectors and page-load failures are reported separately and leave the baseline intact. Watches live in `~/.local/share/browser-pilot/page-watches.json` by default. Browser Pilot reuses one persistent Chromium profile for cookies and authenticated sessions; set `BROWSER_PILOT_PROFILE` to choose its location.

The local product-price example and real-browser smoke are available with:

```sh
python3 scripts/smoke-page-watch.py
```

## Export a browser-visible table

Use `table-export` to preview visible HTML tables by caption, headers, and sample rows, then choose one by number and export its rows to CSV or JSON. Browser Pilot reuses a persistent Chromium profile so cookies and local storage can carry between runs. The default profile is under the user's XDG data directory, and `--profile` or `BROWSER_PILOT_PROFILE` can select another directory. Use `--headed` to log in or interact with the page during selection and extraction.

```sh
browser-pilot table-export https://example.com/orders \
  --out orders.json --next-selector "button.next" --max-pages 3 --headed
```

The output suffix selects CSV or JSON, and `--out` defaults to `table-export.csv`. `--max-pages` is the maximum number of pages including the starting page. `--next-selector` is a CSS selector for the control that advances to the next page. Export stops when the selector is absent, hidden, disabled, or marked `aria-disabled="true"`. The command prints collected page and row counts, writes a source-page manifest beside the output, and expands row and column spans into a rectangular table. It supports ordinary HTML `<table>` structures.

Run the real-browser three-page example with:

```sh
python scripts/smoke-table-export.py
```

To watch the local two-step form workflow in a visible Chromium window, run:

```sh
uv run browser-pilot demo --headed
```

The demo starts a local website, submits the form through Chromium, and stops the server when the run finishes. It writes the server-received synthetic form data to `results/demo/form-submission.json` alongside screenshots and the report. The example name, email, and project details are test values. `browser-pilot demo --out another-folder` changes the output location.

## Recipe format

A recipe is a YAML document with a `name`, an output `format`, and an ordered list of steps. Use `{{url}}` for the URL supplied with `--url`.

```yaml
name: collect-links
format: both
steps:
  - navigate:
      url: "{{url}}"
  - wait-for:
      selector: "body"
  - extract:
      name: links
      selector: "a[href]"
      fields:
        text: text
        href:
          attribute: href
  - screenshot:
      name: page
      full_page: true
```

Supported steps are `navigate` with a URL, `fill` with a selector and value, `click` with a selector, `wait-for` with a selector, `extract` with a name, selector and fields, `extract-table`, and `screenshot` with a name and optional `full_page` flag. An `extract-table` step uses `selector` for the table and `row_selector` for its data rows. Its `columns` mapping uses output field names as keys and CSS selectors within each row as values. The optional `pagination` mapping supplies the next-page selector and maximum page count. `lazy_load` controls scrolling with `scroll`, `wait_ms`, and `max_scrolls`. The bundled `recipes/local-form.yaml` demonstrates a multi-step form with a server-confirmed submission.

Use `--headed` with `run` to watch a recipe in a visible browser window. Recipes only perform the explicit actions they contain. They do not automate login or bypass CAPTCHAs. Keep credentials out of recipe files.

## Development

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync --extra dev
uv run playwright install chromium
uv run pytest
```

The GitHub Actions workflow runs the tests, the fixture extraction smoke command, and the local form demo through the installed CLI entry point in Chromium.
