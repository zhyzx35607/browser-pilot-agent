import json
import sys
from pathlib import Path

from browser_pilot.cli import main
from browser_pilot.form_json_export import run_form_json_export


def _write_form_page(tmp_path: Path) -> tuple[str, dict[str, object]]:
    form_path = tmp_path / "申请表.html"
    form_path.write_text(
        """<!doctype html>
        <html lang="zh-CN">
          <head><meta charset="utf-8"><title>项目申请表</title></head>
          <body><form>
            <label for="full-name">姓名</label>
            <input id="full-name" name="full_name" type="text" value="林晓雨">
            <label for="email">邮箱</label>
            <input id="email" name="email" type="email" value="xiaoyu@example.test">
            <label for="project-type">项目类型</label>
            <select id="project-type" name="project_type">
              <option value="research" selected>调研</option>
              <option value="design">设计</option>
            </select>
            <label for="details">需求描述</label>
            <textarea id="details" name="details">整理现有调研资料</textarea>
            <label for="updates">接收通知</label>
            <input id="updates" name="updates" type="checkbox" value="yes" checked>
            <label for="password">密码</label>
            <input id="password" name="password" type="password" value="秘密123">
            <label for="access-token">访问令牌</label>
            <input id="access-token" name="access_token" type="text" value="token-secret">
            <label for="recovery-code">恢复令牌</label>
            <input id="recovery-code" name="recovery_code" type="text" value="label-secret">
            <input name="csrf_token" type="hidden" value="sensitive-token">
          </form></body>
        </html>""",
        encoding="utf-8",
    )
    expected = {
        "url": form_path.as_uri(),
        "title": "项目申请表",
        "fields": [
            {"label": "姓名", "name": "full_name", "type": "text", "value": "林晓雨"},
            {
                "label": "邮箱",
                "name": "email",
                "type": "email",
                "value": "xiaoyu@example.test",
            },
            {
                "label": "项目类型",
                "name": "project_type",
                "type": "select-one",
                "value": "research",
            },
            {
                "label": "需求描述",
                "name": "details",
                "type": "textarea",
                "value": "整理现有调研资料",
            },
            {"label": "接收通知", "name": "updates", "type": "checkbox", "value": True},
            {"label": "密码", "name": "password", "type": "password", "value": "[已隐藏]"},
            {
                "label": "访问令牌",
                "name": "access_token",
                "type": "text",
                "value": "[已隐藏]",
            },
            {
                "label": "恢复令牌",
                "name": "recovery_code",
                "type": "text",
                "value": "[已隐藏]",
            },
        ],
    }
    return form_path.as_uri(), expected


def test_run_form_json_export_writes_form_values_and_redacts_password(
    tmp_path: Path,
) -> None:
    url, expected = _write_form_page(tmp_path)
    output_path = tmp_path / "exports" / "form.json"

    result = run_form_json_export(
        url,
        out=output_path,
        headed=False,
        profile=tmp_path / "profile",
    )

    assert result == expected
    saved = output_path.read_text(encoding="utf-8")
    assert json.loads(saved) == result
    assert "秘密123" not in saved
    assert "token-secret" not in saved
    assert "label-secret" not in saved
    assert "sensitive-token" not in saved
    assert saved.count("[已隐藏]") == 3


def test_form_json_cli_exports_local_form(tmp_path: Path, monkeypatch) -> None:
    url, expected = _write_form_page(tmp_path)
    output_path = tmp_path / "form.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "browser-pilot",
            "form-json",
            url,
            "--out",
            str(output_path),
            "--profile",
            str(tmp_path / "profile"),
        ],
    )

    assert main() == 0

    saved = output_path.read_text(encoding="utf-8")
    assert json.loads(saved) == expected
    assert "秘密123" not in saved
    assert "token-secret" not in saved
    assert "label-secret" not in saved
    assert "sensitive-token" not in saved
