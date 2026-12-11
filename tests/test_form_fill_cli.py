import json
import os
import subprocess
import threading
from pathlib import Path
from urllib.request import urlopen

import pytest

from browser_pilot.cli import build_parser
from browser_pilot.form_fill import preview_form_fill_csv
from examples.form_fill.server import FormHandler, FormServer

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_form_fill_preview_rejects_duplicate_destination_fields(tmp_path: Path) -> None:
    csv_path = tmp_path / "records.csv"
    csv_path.write_text("姓名,别名\n林晓雨,晓雨\n", encoding="utf-8")

    with pytest.raises(ValueError, match="映射到了同一个网页字段"):
        preview_form_fill_csv(
            csv_path, {"姓名": "full_name", "别名": " Full_Name "}
        )


def test_form_fill_cli_options() -> None:
    args = build_parser().parse_args(
        [
            "form-fill",
            "https://example.test/form",
            "--data",
            "record.json",
            "--headed",
            "--submit",
        ]
    )

    assert args.command == "form-fill"
    assert args.data == Path("record.json")
    assert args.out == Path("results")
    assert args.headed is True
    assert args.submit is True


def test_form_fill_cli_shows_matches_and_saves_review_screenshot(tmp_path: Path) -> None:
    form_path = tmp_path / "form.html"
    form_path.write_text(
        "<!doctype html><html><body><form>"
        '<label for="full-name">Full name</label>'
        '<input id="full-name" name="full_name">'
        '<label for="email">Work email</label>'
        '<input id="email" name="email">'
        "</form></body></html>",
        encoding="utf-8",
    )
    record_path = tmp_path / "record.json"
    record_path.write_text(
        json.dumps(
            {
                "Full name": "Jordan Example",
                "Work email": "jordan@example.test",
                "Unknown field": "leave me out",
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "artifacts"

    result = subprocess.run(
        [
            "uv",
            "run",
            "browser-pilot",
            "form-fill",
            form_path.as_uri(),
            "--data",
            str(record_path),
            "--out",
            str(output_dir),
        ],
        cwd=PROJECT_ROOT,
        input="\n",
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    assert "Matched Full name (Full name): Jordan Example" in result.stdout
    assert "Matched Work email (Work email): jordan@example.test" in result.stdout
    assert "Unmatched fields: Unknown field" in result.stdout
    assert "Form was not submitted." in result.stdout
    screenshots = list(output_dir.glob("*.png"))
    assert len(screenshots) == 1
    assert screenshots[0].read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_form_fill_batch_cli_previews_then_submits_each_csv_row(tmp_path: Path) -> None:
    server = FormServer(("127.0.0.1", 0), FormHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    form_url = f"{base_url}/session/start"
    csv_path = PROJECT_ROOT / "examples" / "form_fill" / "sample.csv"
    mapping_path = PROJECT_ROOT / "examples" / "form_fill" / "mapping.json"
    profile = tmp_path / "profile"
    output_dir = tmp_path / "batch-results"
    command = [
        "uv",
        "run",
        "browser-pilot",
        "form-fill-batch",
        form_url,
        "--csv",
        str(csv_path),
        "--mapping",
        str(mapping_path),
        "--profile",
        str(profile),
        "--out",
        str(output_dir),
    ]
    environment = os.environ.copy()
    environment.setdefault(
        "UV_PROJECT_ENVIRONMENT",
        str(Path(os.environ.get("TMPDIR", "/tmp")) / "venv"),
    )
    try:
        preview = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=120,
            env=environment,
        )
        assert "数据预览：共 3 行" in preview.stdout
        assert "full_name='林晓雨'" in preview.stdout
        assert "仅完成预览，未提交" in preview.stdout
        assert not (output_dir / "form-fill-report.json").exists()
        assert server.submission_count == 0

        executed = subprocess.run(
            [*command, "--execute"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=120,
            env=environment,
        )

        report = json.loads(
            (output_dir / "form-fill-report.json").read_text(encoding="utf-8")
        )
        assert [row["status"] for row in report["rows"]] == [
            "submitted",
            "submitted",
            "submitted",
        ]
        assert all("提交成功：" in row["feedback"] for row in report["rows"])
        assert [row["feedback"].splitlines()[0] for row in report["rows"]] == [
            "提交成功：林晓雨，需求已记录",
            "提交成功：周明，需求已记录",
            "提交成功：陈安，需求已记录",
        ]
        assert "第 3 行：已提交（submitted）" in executed.stdout
        assert server.submission_count == 3
        assert server.submissions == [
            {
                "full_name": "林晓雨",
                "email": "xiaoyu@example.test",
                "project_type": "research",
                "priority": "high",
                "updates": "yes",
                "details": "整理现有调研资料并生成摘要",
            },
            {
                "full_name": "周明",
                "email": "ming@example.test",
                "project_type": "operations",
                "priority": "standard",
                "details": "梳理每周运营数据和交接流程",
            },
            {
                "full_name": "陈安",
                "email": "an@example.test",
                "project_type": "other",
                "priority": "urgent",
                "updates": "yes",
                "details": "制作供团队评审的交互原型",
            },
        ]
        with urlopen(f"{base_url}/status.json", timeout=5) as response:
            assert json.load(response) == {"submission_count": 3}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_form_fill_batch_cli_reports_failed_row_and_continues(tmp_path: Path) -> None:
    server = FormServer(("127.0.0.1", 0), FormHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    csv_path = tmp_path / "records.csv"
    csv_path.write_text(
        "姓名,邮箱,项目类型,优先级,进度通知,需求\n"
        "待修正,bad@example.test,未知项目,普通,no,失败行\n"
        "可提交,ok@example.test,其他,紧急,yes,成功行\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "batch-results"
    command = [
        "uv",
        "run",
        "browser-pilot",
        "form-fill-batch",
        f"{base_url}/session/start",
        "--csv",
        str(csv_path),
        "--mapping",
        str(PROJECT_ROOT / "examples" / "form_fill" / "mapping.json"),
        "--profile",
        str(tmp_path / "profile"),
        "--out",
        str(output_dir),
        "--execute",
    ]
    environment = os.environ.copy()
    environment.setdefault(
        "UV_PROJECT_ENVIRONMENT",
        str(Path(os.environ.get("TMPDIR", "/tmp")) / "venv"),
    )
    try:
        result = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
            env=environment,
        )

        report = json.loads(
            (output_dir / "form-fill-report.json").read_text(encoding="utf-8")
        )
        assert result.returncode == 1
        assert [row["status"] for row in report["rows"]] == ["failed", "submitted"]
        assert "未知项目" in report["rows"][0]["error"]
        assert "提交成功：可提交，需求已记录" in report["rows"][1]["feedback"]
        assert server.submissions == [
            {
                "full_name": "可提交",
                "email": "ok@example.test",
                "project_type": "other",
                "priority": "urgent",
                "updates": "yes",
                "details": "成功行",
            }
        ]
        assert "第 1 行：失败（failed）" in result.stdout
        assert "第 2 行：已提交（submitted）" in result.stdout
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_form_fill_batch_cli_does_not_claim_silent_submit_succeeded(
    tmp_path: Path,
) -> None:
    form_path = tmp_path / "silent-form.html"
    form_path.write_text(
        '<!doctype html><form onsubmit="event.preventDefault()">'
        '<label for="name">姓名</label><input id="name" name="name"></form>',
        encoding="utf-8",
    )
    csv_path = tmp_path / "records.csv"
    csv_path.write_text("姓名\n林晓雨\n", encoding="utf-8")
    mapping_path = tmp_path / "mapping.json"
    mapping_path.write_text(json.dumps({"姓名": "name"}), encoding="utf-8")
    output_dir = tmp_path / "results"
    profile = tmp_path / "profile"
    environment = os.environ.copy()
    environment.setdefault(
        "UV_PROJECT_ENVIRONMENT",
        str(Path(os.environ.get("TMPDIR", "/tmp")) / "venv"),
    )

    result = subprocess.run(
        [
            "uv",
            "run",
            "browser-pilot",
            "form-fill-batch",
            form_path.as_uri(),
            "--csv",
            str(csv_path),
            "--mapping",
            str(mapping_path),
            "--profile",
            str(profile),
            "--out",
            str(output_dir),
            "--execute",
        ],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
    )

    report = json.loads(
        (output_dir / "form-fill-report.json").read_text(encoding="utf-8")
    )
    assert result.returncode == 1
    assert report["rows"][0]["status"] == "failed"
    assert "无法确认提交结果" in report["rows"][0]["error"]


def test_form_fill_batch_cli_marks_ajax_error_feedback_as_failed(
    tmp_path: Path,
) -> None:
    form_path = tmp_path / "error-form.html"
    form_path.write_text(
        '<!doctype html><form onsubmit="event.preventDefault(); '
        "document.querySelector('#submission-feedback').textContent = "
        "'Submission failed: please retry'\">"
        '<label for="name">姓名</label><input id="name" name="name">'
        '<p id="submission-feedback" role="status"></p></form>',
        encoding="utf-8",
    )
    csv_path = tmp_path / "records.csv"
    csv_path.write_text("姓名\n林晓雨\n", encoding="utf-8")
    mapping_path = tmp_path / "mapping.json"
    mapping_path.write_text(json.dumps({"姓名": "name"}), encoding="utf-8")
    output_dir = tmp_path / "results"
    environment = os.environ.copy()
    environment.setdefault(
        "UV_PROJECT_ENVIRONMENT",
        str(Path(os.environ.get("TMPDIR", "/tmp")) / "venv"),
    )

    result = subprocess.run(
        [
            "uv",
            "run",
            "browser-pilot",
            "form-fill-batch",
            form_path.as_uri(),
            "--csv",
            str(csv_path),
            "--mapping",
            str(mapping_path),
            "--profile",
            str(tmp_path / "profile"),
            "--out",
            str(output_dir),
            "--execute",
        ],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
    )

    report = json.loads(
        (output_dir / "form-fill-report.json").read_text(encoding="utf-8")
    )
    assert result.returncode == 1
    assert report["rows"][0]["status"] == "failed"
    assert report["rows"][0]["feedback"] == "Submission failed: please retry"
