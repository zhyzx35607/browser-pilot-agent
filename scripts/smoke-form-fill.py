"""Exercise form inspection, review, and CSV submission against a local form."""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.request import urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = PROJECT_ROOT / "examples" / "form_fill" / "sample.json"
BATCH_CSV_PATH = PROJECT_ROOT / "examples" / "form_fill" / "sample.csv"
BATCH_MAPPING_PATH = PROJECT_ROOT / "examples" / "form_fill" / "mapping.json"
EXPECTED_FIELDS = {
    "姓名",
    "邮箱",
    "项目类型",
    "优先级",
    "接收进度通知",
    "需求说明",
}

sys.path.insert(0, str(PROJECT_ROOT))
from examples.form_fill.server import FormHandler, FormServer


def run_cli(
    command: list[str],
    *,
    environment: dict[str, str],
    input_text: str = "",
    expected_returncode: int = 0,
) -> str:
    result = subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=90,
        env=environment,
        input=input_text,
    )
    if result.returncode != expected_returncode:
        raise RuntimeError(
            f"Browser Pilot command exited {result.returncode}, expected "
            f"{expected_returncode}:\n"
            f"{result.stdout}{result.stderr}"
        )
    return result.stdout


def main() -> None:
    server = FormServer(("127.0.0.1", 0), FormHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with tempfile.TemporaryDirectory(
            prefix="browser-pilot-form-fill-", dir=PROJECT_ROOT
        ) as temp_dir:
            output_dir = Path(temp_dir)
            values_path = output_dir / "form-values.json"
            profile = output_dir / "profile"
            artifacts = output_dir / "artifacts"
            batch_artifacts = output_dir / "batch-artifacts"
            environment = os.environ.copy()
            environment.setdefault(
                "UV_PROJECT_ENVIRONMENT",
                str(Path(os.environ.get("TMPDIR", "/tmp")) / "venv"),
            )
            browser_wrapper = []
            xvfb_run = shutil.which("xvfb-run")
            if not environment.get("DISPLAY") and xvfb_run:
                browser_wrapper = [xvfb_run, "-a"]

            inspect_output = run_cli(
                browser_wrapper
                + [
                    "uv",
                    "run",
                    "browser-pilot",
                    "inspect-form",
                    f"{base_url}/session/start",
                    "--output",
                    str(values_path),
                    "--profile",
                    str(profile),
                ],
                environment=environment,
            )
            template = json.loads(values_path.read_text(encoding="utf-8"))
            if set(template) != EXPECTED_FIELDS:
                raise RuntimeError(f"inspect-form found unexpected fields: {template}")
            if "项目类型 (select-one)" not in inspect_output:
                raise RuntimeError(
                    f"inspect-form did not list the select field:\n{inspect_output}"
                )

            fill_output = run_cli(
                browser_wrapper
                + [
                    "uv",
                    "run",
                    "browser-pilot",
                    "fill-form",
                    f"{base_url}/",
                    "--values",
                    str(DATA_PATH),
                    "--review",
                    "--profile",
                    str(profile),
                    "--out",
                    str(artifacts),
                ],
                environment=environment,
                input_text="\n",
            )
            expected_output = (
                "示例用户",
                "demo@example.test",
                "调研",
                "高",
                "True",
                "Form was not submitted.",
            )
            if any(value not in fill_output for value in expected_output):
                raise RuntimeError(
                    f"fill-form output did not show the expected review:\n{fill_output}"
                )

            screenshot = artifacts / "form-fill.png"
            if not screenshot.is_file() or not screenshot.read_bytes().startswith(
                b"\x89PNG\r\n\x1a\n"
            ):
                raise RuntimeError(f"Expected a form review screenshot at {screenshot}")
            with urlopen(f"{base_url}/status.json", timeout=5) as response:
                status = json.load(response)
            if status != {"submission_count": 0} or server.submission_count != 0:
                raise RuntimeError(f"Review flow submitted the form: {status}")

            batch_command = browser_wrapper + [
                "uv",
                "run",
                "browser-pilot",
                "form-fill-batch",
                base_url,
                "--csv",
                str(BATCH_CSV_PATH),
                "--mapping",
                str(BATCH_MAPPING_PATH),
                "--profile",
                str(profile),
                "--out",
                str(batch_artifacts),
            ]
            preview_output = run_cli(batch_command, environment=environment)
            if "数据预览：共 3 行" not in preview_output or "仅完成预览，未提交" not in preview_output:
                raise RuntimeError(f"form-fill-batch did not show its preview:\n{preview_output}")
            if server.submission_count != 0:
                raise RuntimeError("form-fill-batch preview submitted form data")

            batch_output = run_cli(
                batch_command + ["--execute"], environment=environment
            )
            report_path = batch_artifacts / "form-fill-report.json"
            if not report_path.is_file():
                raise RuntimeError(f"Expected a row-level report at {report_path}")
            report = json.loads(report_path.read_text(encoding="utf-8"))
            expected_feedback = [
                "提交成功：林晓雨，需求已记录",
                "提交成功：周明，需求已记录",
                "提交成功：陈安，需求已记录",
            ]
            if [row["status"] for row in report["rows"]] != ["submitted"] * 3:
                raise RuntimeError(f"Batch report contains unsuccessful rows: {report}")
            feedback_headers = [
                row["feedback"].splitlines()[0] for row in report["rows"]
            ]
            if feedback_headers != expected_feedback:
                raise RuntimeError(f"Batch report did not capture page feedback: {report}")
            if "第 3 行：已提交（submitted）" not in batch_output:
                raise RuntimeError(f"form-fill-batch output omitted row results:\n{batch_output}")
            with urlopen(f"{base_url}/submissions.json", timeout=5) as response:
                actual_submissions = json.load(response)["submissions"]
            expected_submissions = [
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
            if actual_submissions != expected_submissions or server.submission_count != 3:
                raise RuntimeError(f"Unexpected form submissions: {actual_submissions}")

            failure_csv = output_dir / "failure-and-recovery.csv"
            with BATCH_CSV_PATH.open(encoding="utf-8-sig", newline="") as source:
                reader = csv.reader(source)
                headers = next(reader)
            with failure_csv.open("w", encoding="utf-8", newline="") as target:
                writer = csv.writer(target)
                writer.writerow(headers)
                writer.writerow(
                    ["邮箱缺失", "", "调研", "普通", "no", "必填邮箱缺失"]
                )
                writer.writerow(
                    ["后续成功记录", "later@example.test", "调研", "高", "yes", "失败行后的有效记录"]
                )

            recovery_artifacts = output_dir / "recovery-artifacts"
            recovery_command = [
                "uv",
                "run",
                "browser-pilot",
                "form-fill-batch",
                base_url,
                "--csv",
                str(failure_csv),
                "--mapping",
                str(BATCH_MAPPING_PATH),
                "--profile",
                str(profile),
                "--out",
                str(recovery_artifacts),
                "--execute",
            ]
            recovery_output = run_cli(
                browser_wrapper + recovery_command,
                environment=environment,
                expected_returncode=1,
            )
            recovery_report = json.loads(
                (recovery_artifacts / "form-fill-report.json").read_text(
                    encoding="utf-8"
                )
            )
            recovery_rows = recovery_report["rows"]
            if [row["status"] for row in recovery_rows] != ["failed", "submitted"]:
                raise RuntimeError(f"Failure recovery did not continue to the next row: {recovery_report}")
            if "网页表单校验失败" not in recovery_rows[0].get("error", ""):
                raise RuntimeError(f"Missing required email was not reported: {recovery_report}")
            if (
                recovery_rows[1]["feedback"].splitlines()[0]
                != "提交成功：后续成功记录，需求已记录"
            ):
                raise RuntimeError(f"The later row did not capture its page feedback: {recovery_report}")
            if "第 2 行：已提交（submitted）" not in recovery_output:
                raise RuntimeError(f"CLI omitted the later successful row:\n{recovery_output}")

            with urlopen(f"{base_url}/submissions.json", timeout=5) as response:
                final_submissions = json.load(response)["submissions"]
            if (
                len(final_submissions) != 4
                or final_submissions[-1]["full_name"] != "后续成功记录"
                or server.submission_count != 4
            ):
                raise RuntimeError(f"The row after the failure was not submitted: {final_submissions}")

            print("Form-fill smoke passed with the local authenticated form.")
            print("inspect-form and fill-form completed their existing session checks.")
            print("form-fill-batch previewed and submitted three rows, then recovered after a required-field failure.")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
