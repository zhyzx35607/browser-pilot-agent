#!/usr/bin/env python3
"""Run the real-Chromium paginated table export smoke test."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from smoke_paginated_table_csv import PROJECT_ROOT, main as run_smoke


def main() -> int:
    """Run the shared smoke workflow with the project's official CLI entrypoint."""
    if shutil.which("browser-pilot"):
        return run_smoke()

    # Source checkouts do not always have the project console script installed.
    # Expose the same browser_pilot.cli entrypoint to the subprocess-based smoke
    # workflow so its browser and export checks still run through the real CLI.
    with tempfile.TemporaryDirectory(prefix="browser-pilot-cli-") as directory:
        cli_path = Path(directory) / "browser-pilot"
        cli_path.write_text(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            f"sys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
            "from browser_pilot.cli import main\n"
            "raise SystemExit(main())\n",
            encoding="utf-8",
        )
        cli_path.chmod(0o755)

        original_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{directory}{os.pathsep}{original_path}"
        try:
            return run_smoke()
        finally:
            os.environ["PATH"] = original_path


if __name__ == "__main__":
    raise SystemExit(main())
