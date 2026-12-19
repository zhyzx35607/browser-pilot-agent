#!/usr/bin/env python3
"""用正式 CLI 和已安装 Chromium 验证表单 JSON 导出及密码遮蔽。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterator


ROOT = Path(__file__).resolve().parents[1]
PASSWORD_VALUE = "private-password-sentinel"
TOKEN_VALUE = "private-token-sentinel"


def _walk_objects(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_objects(child)


def _is_masked(value: Any) -> bool:
    if value is None or value == "":
        return True
    if not isinstance(value, str):
        return False
    normalized = value.strip().casefold()
    if not normalized:
        return True
    if all(character in "*•●·" for character in normalized):
        return True
    return any(marker in normalized for marker in ("redacted", "masked", "脱敏", "隐藏"))


def main() -> None:
    html = """<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Form JSON smoke</title>
<form>
  <label for="display-name">Display name</label>
  <input id="display-name" name="display_name" type="text" value="Taylor Example">
  <label for="email">Email</label>
  <input id="email" name="email" type="email" value="taylor@example.test">
  <label for="password">Password</label>
  <input id="password" name="password" type="password" value="private-password-sentinel">
  <label for="access-token">Access token</label>
  <input id="access-token" name="access_token" type="text" value="private-token-sentinel">
  <label for="recovery-code">Recovery token</label>
  <input id="recovery-code" name="recovery_code" type="text" value="private-label-token-sentinel">
</form></html>
"""
    cli = shutil.which("browser-pilot")
    command_prefix = [cli] if cli else [sys.executable, "-m", "browser_pilot.cli"]

    with tempfile.TemporaryDirectory(prefix="browser-pilot-form-json-") as temp:
        work = Path(temp)
        fixture = work / "form.html"
        output = work / "form.json"
        profile = work / "profile"
        fixture.write_text(html, encoding="utf-8")
        result = subprocess.run(
            [
                *command_prefix,
                "form-json",
                fixture.as_uri(),
                "--out",
                str(output),
                "--profile",
                str(profile),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(
                "form-json CLI failed with exit code "
                f"{result.returncode}\n{result.stdout}{result.stderr}"
            )
        if not output.is_file():
            raise AssertionError(f"CLI did not create the JSON export: {output}")

        serialized = output.read_text(encoding="utf-8")
        try:
            data = json.loads(serialized)
        except json.JSONDecodeError as error:
            raise AssertionError(f"CLI output is not valid JSON: {error}") from error

        objects = list(_walk_objects(data))
        text_field = next(
            (field for field in objects if field.get("name") == "display_name"), None
        )
        if text_field is None:
            raise AssertionError("JSON export is missing the display_name field")
        expected_text = {
            "label": "Display name",
            "name": "display_name",
            "type": "text",
            "value": "Taylor Example",
        }
        for key, expected in expected_text.items():
            if text_field.get(key) != expected:
                raise AssertionError(
                    f"display_name {key!r} is {text_field.get(key)!r}; "
                    f"expected {expected!r}"
                )

        password_field = next(
            (field for field in objects if field.get("name") == "password"), None
        )
        if password_field is None or password_field.get("type") != "password":
            raise AssertionError("JSON export is missing the password field metadata")
        if "value" not in password_field or not _is_masked(password_field["value"]):
            raise AssertionError("password value is not masked in the JSON export")
        if PASSWORD_VALUE in serialized:
            raise AssertionError("password sentinel leaked into the JSON export")

        token_field = next(
            (field for field in objects if field.get("name") == "access_token"), None
        )
        if token_field is None or token_field.get("value") != "[已隐藏]":
            raise AssertionError("sensitive token field is not masked in the JSON export")
        if TOKEN_VALUE in serialized:
            raise AssertionError("token sentinel leaked into the JSON export")

        labelled_token_field = next(
            (field for field in objects if field.get("name") == "recovery_code"), None
        )
        if labelled_token_field is None or labelled_token_field.get("value") != "[已隐藏]":
            raise AssertionError("sensitive labelled field is not masked in the JSON export")
        if "private-label-token-sentinel" in serialized:
            raise AssertionError("labelled-token sentinel leaked into the JSON export")

        print(f"PASS: form JSON fields and sensitive-value masking verified; export: {output}")


if __name__ == "__main__":
    main()
