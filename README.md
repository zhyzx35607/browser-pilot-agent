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

Supported steps are `navigate` with a URL, `fill` with a selector and value, `click` with a selector, `wait-for` with a selector, `extract` with a name, selector and fields, and `screenshot` with a name and optional `full_page` flag. An extraction field can read element text or an HTML attribute. The bundled `recipes/local-form.yaml` demonstrates a multi-step form with a server-confirmed submission.

Use `--headed` with `run` to watch a recipe in a visible browser window. Recipes only perform the explicit actions they contain. They do not automate login or bypass CAPTCHAs. Keep credentials out of recipe files.

## Development

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync --extra dev
uv run playwright install chromium
uv run pytest
```

The GitHub Actions workflow runs the tests and launches the demo through the installed CLI entry point in Chromium.
