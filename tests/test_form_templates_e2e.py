import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qsl

import pytest
from playwright.sync_api import expect, sync_playwright

from browser_pilot.form_templates.store import FormTemplateStore
from browser_pilot.form_templates.studio import open_studio


@pytest.fixture
def form_site():
    submissions = []
    snapshots = []

    class Handler(BaseHTTPRequestHandler):
        def send_html(self, html: str) -> None:
            body = html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            extension = '<label>分机<input name="extension"></label>'
            prefilled = self.path == "/prefilled"
            observe = """<script>
              function snapshot() {
                const request = new XMLHttpRequest();
                request.open('POST', '/snapshot', false);
                request.send(new URLSearchParams(new FormData(document.forms[0])).toString());
              }
              snapshot();
              document.addEventListener('input', snapshot);
            </script>""" if prefilled else ""
            self.send_html(f"""<!doctype html><html lang="zh-CN"><form method="post">
              <label>姓名<input name="applicant" value="{'页面已有姓名' if prefilled else ''}" required></label>
              <label>说明<textarea name="notes">{'页面已有说明' if prefilled else ''}</textarea></label>
              {extension if self.path in {'/', '/prefilled'} else ''}
              <button>提交申请</button>
            </form>{observe}</html>""")

        def do_POST(self) -> None:
            data = self.rfile.read(int(self.headers["Content-Length"]))
            values = dict(parse_qsl(data.decode(), keep_blank_values=True))
            if self.path == "/snapshot":
                snapshots.append(values)
                self.send_html("")
                return
            submissions.append(values)
            self.send_html("<h1>申请已收到</h1>")

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/", submissions, snapshots
        finally:
            server.shutdown()
            thread.join(timeout=2)


@pytest.fixture
def template_cli(tmp_path: Path):
    profile = tmp_path / "profile"

    def cli(*args: str) -> str:
        result = subprocess.run(
            [sys.executable, "-m", "browser_pilot.cli", "form-template", *args,
             "--profile", str(profile)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    return cli


def test_template_cli_manages_and_fills_csv_rows(form_site, template_cli, tmp_path: Path) -> None:
    url, submissions, _ = form_site
    cli = template_cli
    cli("create", "申请", url, "--set", "姓名=林晓雨", "--set", "notes=初稿")
    cli("copy", "申请", "副本")
    assert "副本" in cli("list")
    cli("edit", "申请", "--set", "notes=定稿")
    assert "定稿" in cli("show", "申请")
    assert "初稿" in cli("show", "副本")
    cli("delete", "副本")
    assert FormTemplateStore(tmp_path / "profile").list() == ["申请"]

    preview = cli(
        "preview", "申请", "--url", url + "new", "--set", "姓名=周明",
        "--out", str(tmp_path / "preview"),
    )
    assert "周明" in preview and "分机" in preview and "跳过" in preview
    csv = tmp_path / "records.csv"
    csv.write_text("姓名\n周明\n陈安\n", encoding="utf-8")
    output = tmp_path / "results"
    cli("fill", "申请", "--csv", str(csv), "--out", str(output))
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert [row["filled"]["姓名"] for row in report["rows"]] == ["周明", "陈安"]
    assert all(row["filled"]["说明"] == "定稿" for row in report["rows"])
    assert all("分机" in row["skipped"] for row in report["rows"])
    assert "林晓雨" in cli("show", "申请")
    assert submissions == []


def test_template_cli_preserves_unselected_fields_and_enables_runtime_overrides(
    form_site, template_cli, tmp_path: Path
) -> None:
    url, submissions, snapshots = form_site
    cli = template_cli
    cli("create", "仅填姓名", url, "--set", "applicant=林晓雨")
    store = FormTemplateStore(tmp_path / "profile")
    saved = store.get("仅填姓名")
    assert {field["name"]: field["skip"] for field in saved["fields"]} == {
        "applicant": False, "notes": True, "extension": True,
    }
    initial = {"applicant": "页面已有姓名", "notes": "页面已有说明", "extension": ""}
    preview_dir = tmp_path / "preview"
    cli(
        "preview", "仅填姓名", "--url", url + "prefilled", "--set", "applicant=预览姓名",
        "--out", str(preview_dir),
    )
    preview = json.loads((preview_dir / "preview.json").read_text(encoding="utf-8"))
    assert {field["name"]: field["status"] for field in preview["fields"]} == {
        "applicant": "matched", "notes": "skipped", "extension": "skipped",
    }
    assert preview["fields"][0]["value"] == "预览姓名"
    assert snapshots == [initial]
    assert store.get("仅填姓名") == saved

    output = tmp_path / "selected"
    cli("fill", "仅填姓名", "--url", url + "prefilled", "--out", str(output))
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))["rows"][0]
    assert report["filled"] == {"姓名": "林晓雨"}
    assert set(report["skipped"]) == {"说明", "分机"}
    assert snapshots[-1] == {**initial, "applicant": "林晓雨"}
    assert store.get("仅填姓名") == saved

    override_output = tmp_path / "override"
    cli(
        "fill", "仅填姓名", "--url", url + "prefilled", "--set", "notes=临时说明",
        "--out", str(override_output),
    )
    report = json.loads((override_output / "report.json").read_text(encoding="utf-8"))["rows"][0]
    assert report["filled"] == {"姓名": "林晓雨", "说明": "临时说明"}
    assert snapshots[-1] == {**initial, "applicant": "林晓雨", "notes": "临时说明"}
    assert store.get("仅填姓名") == saved
    assert submissions == []


def test_studio_saves_reopens_previews_and_fills_before_manual_submit(
    form_site, tmp_path: Path
) -> None:
    url, submissions, _ = form_site
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context()
        context.on("page", lambda tab: tab.on("pageerror", lambda err: errors.append(str(err))))
        context.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        context.on("response", lambda res: errors.append(res.url) if res.status >= 500 else None)
        target = context.new_page()
        target.goto(url)
        studio = open_studio(target, FormTemplateStore(tmp_path))
        studio.get_by_test_id("name").fill("入职")
        for index, value in enumerate(["林晓雨", "入职登记", "123"]):
            studio.get_by_test_id(f"value-{index}").fill(value)
        studio.get_by_test_id("save").click()
        expect(studio.get_by_test_id("template-select")).to_have_value("入职")
        studio.close()

        studio = open_studio(target, FormTemplateStore(tmp_path), "入职")
        control = studio.get_by_test_id
        expect(control("value-0")).to_have_value("林晓雨")
        control("value-0").fill("陈安")
        control("url").fill(url + "new")
        control("preview").click()
        expect(control("field-row-2")).to_contain_text("未找到")
        expect(target.get_by_label("姓名")).to_have_value("")
        expect(target.get_by_label("说明")).to_have_value("")
        target.get_by_label("姓名").fill("页面已有姓名")
        target.get_by_label("说明").fill("页面已有说明")
        control("preview").click()
        expect(control("field-row-2")).to_contain_text("未找到")
        expect(target.get_by_label("姓名")).to_have_value("页面已有姓名")
        expect(target.get_by_label("说明")).to_have_value("页面已有说明")
        control("skip-1").check()
        control("skip-2").check()
        control("fill").click()
        expect(target.get_by_label("姓名")).to_have_value("陈安")
        expect(target.get_by_label("说明")).to_have_value("页面已有说明")
        expect(control("field-status-0")).to_have_text("已填入")
        expect(control("field-status-1")).to_have_text("跳过")

        control("skip-1").uncheck()

        target.reload()
        control("fill").click()
        expect(target.get_by_label("姓名")).to_have_value("陈安")
        expect(target.get_by_label("说明")).to_have_value("入职登记")
        assert submissions == []
        control("focus").click()
        target.get_by_role("button", name="提交申请").click()
        expect(target.get_by_role("heading")).to_have_text("申请已收到")
        assert submissions == [{"applicant": "陈安", "notes": "入职登记"}]
        browser.close()
    assert not errors


def test_studio_edits_copies_and_deletes_saved_templates(form_site, tmp_path: Path) -> None:
    url, _, _ = form_site
    store = FormTemplateStore(tmp_path)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context()
        target = context.new_page()
        target.goto(url)
        studio = open_studio(target, store)
        control = studio.get_by_test_id
        control("name").fill("原始模板")
        control("value-0").fill("初始值")
        control("save").click()
        expect(control("template-select")).to_have_value("原始模板")

        control("name").fill("复制模板")
        studio.get_by_role("button", name="复制").click()
        expect(control("template-select")).to_have_value("复制模板")
        control("value-0").fill("编辑后的值")
        control("save").click()
        assert store.get("复制模板")["fields"][0]["value"] == "编辑后的值"
        assert store.get("原始模板")["fields"][0]["value"] == "初始值"

        studio.get_by_role("button", name="删除").click()
        expect(control("template-select")).to_have_value("")
        assert store.list() == ["原始模板"]
        control("template-select").select_option("原始模板")
        expect(control("name")).to_have_value("原始模板")
        studio.get_by_role("button", name="删除").click()
        expect(control("template-select")).to_have_value("")
        assert store.list() == []
        browser.close()
