# Record and replay a form

This local fixture accepts a project request and writes the submitted fields to `results/recorder-fixture/submission.json`. It uses only Python's standard library and binds to localhost.

Install Browser Pilot and Chromium if needed.

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync
uv run playwright install chromium
```

Start the fixture in one terminal.

```sh
python3 examples/recorder/server.py --out examples/recorder/results/submission.json
```

In another terminal, start a headed recording session at the printed local URL and save the recipe as `examples/recorder/form.yaml`.

```sh
uv run browser-pilot record http://127.0.0.1:8765 --output examples/recorder/form.yaml
```

In Chromium, enter `Morgan Example` as the name, `morgan@example.test` as the email, choose **Research**, enter `A recipe recorded from a real browser session.` in Details, then click **Send request**. Finish the recording with the key shown by the recorder. Review the captured steps in the terminal summary, then open the YAML and add the following actions after the recorded submit click. These export the confirmation screenshot and the submitted text value when the recipe is replayed.

```yaml
  - wait-for:
      selector: "#confirmation"
  - screenshot:
      name: submitted-form
      full_page: true
  - extract:
      name: submitted-value
      selector: "#submitted-value"
      fields:
        value: text
```

Replay the editable recipe.

```sh
uv run browser-pilot run examples/recorder/form.yaml --out examples/recorder/results
```

Check `examples/recorder/results/submission.json` for the values received by the fixture. It should contain the recorded name, email, category, and details. The replay folder contains `submitted-form.png`, `submitted-value.json`, and a run report. Edit `form.yaml` before replay to change selectors, values, waits, screenshots, or extraction fields.
