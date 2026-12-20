"""用真实 Chromium 验证正式 extract CLI 的本地 CSV 提取路径。"""

from __future__ import annotations

import csv
import os
import sys
import tempfile
from pathlib import Path

try:
    from scripts.smoke_extract_ci_recovery import (
        ARTICLE_ROWS,
        REDACTED_VALUES,
        RECIPE,
        isolated_environment,
        register_redacted_path,
        resolve_cli,
        run_cli,
        sanitize_log_text,
        serve_fixture,
        validate_with_playwright,
    )
except ModuleNotFoundError:
    from smoke_extract_ci_recovery import (
        ARTICLE_ROWS,
        REDACTED_VALUES,
        RECIPE,
        isolated_environment,
        register_redacted_path,
        resolve_cli,
        run_cli,
        sanitize_log_text,
        serve_fixture,
        validate_with_playwright,
    )


def validate_csv(output_path: Path, page_url: str) -> None:
    if not output_path.is_file():
        raise RuntimeError("正式 extract 命令没有写入 CSV 结果")

    with output_path.open(encoding="utf-8", newline="") as output_file:
        rows = list(csv.DictReader(output_file))

    expected_rows = [
        {
            "title": ARTICLE_ROWS[0]["title"],
            "body": ARTICLE_ROWS[0]["body"],
            "source_url": page_url,
        }
    ]
    if rows != expected_rows:
        raise RuntimeError(f"CSV 提取内容不符：预期 {expected_rows!r}，实际为 {rows!r}")

    for artifact_path in (
        output_path.with_suffix(".png"),
        output_path.with_suffix(".report.md"),
    ):
        if not artifact_path.is_file() or artifact_path.stat().st_size == 0:
            raise RuntimeError(f"正式 extract 命令未写入有效产物：{artifact_path.name}")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser()
    if not temporary_root.is_dir() or not os.access(temporary_root, os.W_OK):
        raise RuntimeError("TMPDIR 必须是已存在且可写的目录")
    temporary_root = temporary_root.resolve()
    register_redacted_path(temporary_root)
    if not RECIPE.is_file():
        raise RuntimeError("仓库中的网页提取配方不存在")

    cli = resolve_cli()
    if cli == [sys.executable, "-m", "browser_pilot.cli"]:
        raise RuntimeError("未找到已安装的 browser-pilot 正式命令")

    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-current-ci-recovery-", dir=temporary_root
    ) as temporary_directory:
        output_dir = Path(temporary_directory)
        register_redacted_path(output_dir)
        profile_dir = output_dir / "profile"
        profile_dir.mkdir()
        output_path = output_dir / "article.csv"
        environment = isolated_environment(output_dir, profile_dir)

        with serve_fixture() as page_url:
            validate_with_playwright(page_url)
            command = [
                *cli,
                "extract",
                str(RECIPE),
                "--url",
                page_url,
                "--out",
                str(output_path),
                "--profile",
                str(profile_dir),
            ]
            run_cli(command, environment, REDACTED_VALUES)
            validate_csv(output_path, page_url)

    print("正式 browser-pilot extract 已通过真实 Chromium 本地 CSV 提取核验。")
    return 0


if __name__ == "__main__":
    try:
        exit_code = main()
    except Exception as exc:
        safe_message = sanitize_log_text(str(exc), REDACTED_VALUES)
        raise SystemExit(f"烟测失败：{safe_message}") from None
    raise SystemExit(exit_code)
