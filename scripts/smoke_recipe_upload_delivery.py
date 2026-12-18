#!/usr/bin/env python3
"""通过正式 CLI、真实 Chromium 和 HTTP 接收端验证本地文件交付。"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image
import yaml


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_DIR = ROOT / "docs" / "validation" / "artifacts" / "browser-upload-round2"
ATTACHMENTS = {
    "synthetic-alpha.txt": b"Synthetic upload fixture alpha\n",
    "synthetic-beta.bin": bytes(range(32)),
}


class UploadHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/":
            self.send_error(404)
            return
        page = (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            "<title>本地附件接收演示</title><style>"
            "body{font:18px sans-serif;max-width:720px;margin:64px auto;padding:24px;"
            "color:#172554;background:#f8fafc}main{padding:32px;background:white;"
            "border:1px solid #cbd5e1;border-radius:16px}button{padding:12px 20px;"
            "margin-top:20px;background:#1d4ed8;color:white;border:0;border-radius:8px}"
            "li{margin:8px}</style><main><h1>本地附件接收演示</h1>"
            "<p>选中的合成附件会发送到此本机演示服务。</p>"
            "<form method='post' enctype='multipart/form-data'>"
            "<label for='attachments'>选择一个或多个附件</label><br>"
            "<input id='attachments' name='attachments' type='file' multiple required>"
            "<br><button type='submit'>发送到本地接收端</button></form></main></html>"
        ).encode("utf-8")
        self._send_page(page)

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        message = BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: "
            + self.headers.get("Content-Type", "").encode("ascii", "replace")
            + b"\r\nMIME-Version: 1.0\r\n\r\n"
            + body
        )
        received = []
        for part in message.iter_parts():
            if part.get_param("name", header="content-disposition") != "attachments":
                continue
            filename = part.get_filename()
            if filename:
                content = part.get_payload(decode=True) or b""
                received.append(
                    {
                        "filename": filename,
                        "bytes": len(content),
                        "sha256": hashlib.sha256(content).hexdigest(),
                        "content": content,
                    }
                )
        self.server.received = received
        rendered_names = "".join(
            f"<li>{item['filename']}: {item['bytes']} 字节，SHA-256 "
            f"{item['sha256']}</li>"
            for item in received
        )
        page = (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            "<title>本地接收端已收到附件</title><style>"
            "body{font:18px sans-serif;max-width:720px;margin:64px auto;padding:24px;"
            "color:#14532d;background:#f0fdf4}main{padding:32px;background:white;"
            "border:1px solid #86efac;border-radius:16px}</style><main>"
            "<h1>本地接收端已收到附件</h1><ul>"
            + rendered_names
            + "</ul></main></html>"
        ).encode("utf-8")
        self._send_page(page)

    def _send_page(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


class UploadServer(ThreadingHTTPServer):
    received: list[dict[str, object]]


def redact(value: str, replacements: dict[str, str]) -> str:
    for secret, replacement in sorted(replacements.items(), key=lambda item: -len(item[0])):
        if secret:
            value = value.replace(secret, replacement)
    return value


def main() -> int:
    cli = shutil.which("browser-pilot")
    if cli is None:
        environment = Path(sys.prefix)
        candidate = environment / ("Scripts/browser-pilot.exe" if os.name == "nt" else "bin/browser-pilot")
        cli = str(candidate) if candidate.is_file() else "browser-pilot"

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    with tempfile.TemporaryDirectory(prefix="browser-pilot-upload-", dir=temporary_parent) as temp:
        workspace = Path(temp).resolve()
        replacements = {
            "工作区": (str(ROOT.resolve()), "<工作区>"),
            "临时目录": (str(workspace), "<临时目录>"),
            "临时目录根": (str(temporary_parent.resolve()), "<临时目录根>"),
            "用户目录": (str(Path.home().resolve()), "<用户目录>"),
            "CLI 可执行文件": (
                str(Path(shutil.which(cli) or cli).resolve()),
                "<browser-pilot>",
            ),
        }
        redaction_map = {value: replacement for value, replacement in replacements.values()}
        for filename, content in ATTACHMENTS.items():
            (workspace / filename).write_bytes(content)
        server = UploadServer(("127.0.0.1", 0), UploadHandler)
        server.received = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}/"
        replacements["动态地址"] = (
            base_url.rstrip("/"),
            "<本机 HTTP 页面>",
        )
        redaction_map[base_url.rstrip("/")] = "<本机 HTTP 页面>"
        recipe_path = workspace / "upload.yaml"
        recipe = {
            "name": "本地指定附件交付验收",
            "steps": [
                {"navigate": {"url": base_url}},
                {"upload": {"label": "选择一个或多个附件", "files": list(ATTACHMENTS)}},
                {"screenshot": {"name": "01-selected-files.png"}},
                {"click": {"selector": "button[type=submit]"}},
                {"assert": {"selector": "h1", "text": "本地接收端已收到附件"}},
                {"screenshot": {"name": "02-http-receipt.png"}},
            ],
        }
        recipe_path.write_text(
            yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        output_dir = workspace / "run"
        command = [cli, "recipe", "replay", str(recipe_path), "--out", str(output_dir)]
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            result = subprocess.run(
                command,
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=120,
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        expected = [
            {
                "filename": name,
                "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "content": content,
            }
            for name, content in ATTACHMENTS.items()
        ]
        if result.returncode != 0:
            raise RuntimeError(f"正式 CLI 上传烟测失败：{result.stderr}\n{result.stdout}")
        if server.received != expected:
            raise AssertionError("HTTP 接收端收到的文件名、数量或字节内容不匹配")
        records = list((output_dir / "runs").glob("*/run.json"))
        if len(records) != 1:
            raise AssertionError("未生成唯一的 CLI 运行记录")
        record = json.loads(records[0].read_text(encoding="utf-8"))
        upload_record = record["steps"][1]
        if record["status"] != "success" or upload_record["status"] != "success":
            raise AssertionError("正式 CLI 上传步骤没有成功完成")
        if "尚未确认网站接收" not in result.stdout:
            raise AssertionError("CLI 上传结果未区分控件交付和网站接收确认")
        screenshots = sorted(output_dir.glob("01-selected-files.png")) + sorted(
            output_dir.glob("02-http-receipt.png")
        )
        if len(screenshots) != 2:
            raise AssertionError("未生成选择附件和 HTTP 收件确认两张截图")
        screenshot_evidence = []
        for screenshot in screenshots:
            with Image.open(screenshot) as image:
                image.verify()
            target = EVIDENCE_DIR / screenshot.name
            shutil.copyfile(screenshot, target)
            screenshot_evidence.append(target.name)

        cli_output = redact(result.stdout.strip(), redaction_map)
        cli_error = redact(result.stderr.strip(), redaction_map)
        for category, (value, _) in replacements.items():
            if value and (value in cli_output or value in cli_error):
                raise AssertionError(f"脱敏后的命令输出仍包含本机信息：{category}")
        if upload_record["result"] != (
            f"Delivered {len(ATTACHMENTS)} file(s) to label "
            "'选择一个或多个附件'; website receipt not confirmed"
        ):
            raise AssertionError("CLI 运行记录中的控件交付数量或状态不正确")
        evidence = {
            "result": "通过",
            "verification": "正式 browser-pilot CLI 子进程 + Chromium + 本地 HTTP multipart 接收端",
            "command": redact(shlex.join(command), redaction_map),
            "exit_code": result.returncode,
            "browser_page": "本地合成页面；截图不包含浏览器地址栏或本机路径",
            "delivered_to_file_control": {
                "count": len(ATTACHMENTS),
                "message": "CLI 明确说明已交给控件，尚未确认网站接收",
            },
            "http_receiver_confirmed": [
                {key: item[key] for key in ("filename", "bytes", "sha256")}
                for item in server.received
            ],
            "cli_stdout": cli_output,
            "cli_stderr": cli_error,
            "screenshots": screenshot_evidence,
            "run_record_status": record["status"],
        }
        serialized_evidence = json.dumps(evidence, ensure_ascii=False)
        if any(
            value in serialized_evidence
            for value, _ in replacements.values()
            if value
        ):
            raise AssertionError("验收记录仍含未脱敏的本机路径或动态地址")
        (EVIDENCE_DIR / "execution.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(cli_output)
        print("通过：服务端已核对两个合成文件的名称、数量和 SHA-256 字节摘要。")
        print("证据：docs/validation/artifacts/browser-upload-round2/execution.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
