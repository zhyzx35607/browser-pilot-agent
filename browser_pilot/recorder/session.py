"""Run a headed Playwright session and record interactions as recipe steps."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from ..action_recorder import ActionRecorder
from ..browser_session import open_browser_session, save_browser_session
from .serialization import serialize_recipe
from .studio import EDITOR_SCRIPT, edited_steps


def capture_session(
    url: str,
    output_path: str | Path,
    headed: bool = True,
    stop_after: float | None = None,
    recipe_name: str | None = None,
    profile: str | Path | None = None,
) -> dict[str, Any]:
    """Open a headed browser, record interactions, and save the recipe on close.

    The in-page editor shows and saves recorded steps. Ctrl+Alt+Shift+S captures a
    screenshot, Ctrl+Alt+Shift+W records a visible-element wait, Ctrl+Alt+Shift+A
    records an assertion, and Ctrl+Alt+Shift+E extracts text from the active or
    hovered element. ``stop_after`` is useful for scripted smoke recordings.
    """
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    recipe_name = recipe_name or path.stem
    steps: list[dict[str, Any]] = []
    screenshots: list[str] = []
    screenshot_number = 0

    def append(action: str, config: dict[str, Any], description: str) -> None:
        config["description"] = description
        steps.append({action: config})
        render_steps()

    def render_steps() -> None:
        try:
            page.evaluate(
                "steps => window.__browserPilotRenderSteps?.(steps)", steps
            )
        except Exception:
            # Full navigations briefly replace the document; DOMContentLoaded
            # below renders the current steps in the newly injected editor.
            pass

    def append_navigation(target: str) -> None:
        # User actions already reproduce the destination when a recipe runs.
        # A trailing captured URL would hard-code the original form values and
        # override edits made to an earlier fill/select step.
        if steps and next(iter(steps[-1])) in {"click", "fill", "select"}:
            return
        if steps:
            previous = next(iter(steps[-1].values()))
            if next(iter(steps[-1])) == "navigate" and previous.get("url") == target:
                return
        append(
            "navigate",
            {"url": target, "wait_until": "domcontentloaded"},
            f"打开页面：{target}",
        )

    def save_recipe() -> None:
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                if path.suffix.lower() == ".json":
                    content = json.dumps(
                        {"name": recipe_name, "steps": steps},
                        ensure_ascii=False,
                        indent=2,
                    ) + "\n"
                else:
                    content = serialize_recipe(recipe_name, steps)
                temporary_file.write(content)
            temporary_path.chmod(0o600)
            temporary_path.replace(path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def on_record(source: dict[str, Any], event: dict[str, Any]) -> None:
        nonlocal screenshot_number
        frame = source.get("frame")
        if frame is not None and (frame.is_detached() or frame != page.main_frame):
            return

        event_type = event.get("type")
        if event_type == "screenshot":
            screenshot_number += 1
            name = f"{recipe_name}-recorded-{screenshot_number:03d}.png"
            screenshot_path = path.parent / name
            page.screenshot(path=str(screenshot_path), full_page=True)
            screenshot_path.chmod(0o600)
            screenshots.append(str(screenshot_path))
            append("screenshot", {"name": name, "full_page": True}, "截取整页截图")
            print(f"已截取整页截图：{screenshot_path}")
            return

        if event_type == "navigate":
            target = str(event.get("url") or page.url)
            append_navigation(target)
            return

        selector = str(event.get("selector") or "")
        candidates = event.get("selector_candidates")
        label = str(event.get("label") or selector)
        config: dict[str, Any] = {"selector": selector}
        if isinstance(candidates, list) and candidates:
            config["selector_candidates"] = [str(candidate) for candidate in candidates[:4]]
        if event_type == "click":
            append("click", config, f"点击“{label}”")
        elif event_type == "fill":
            config["value"] = event.get("value", "")
            append("fill", config, f"填写“{label}”")
        elif event_type == "select":
            config["value"] = event.get("value", "")
            append("select", config, f"选择“{label}”")
        elif event_type == "extract":
            config["name"] = f"text-{len(steps) + 1}"
            config["fields"] = {"text": "text"}
            append("extract", config, f"提取“{label}”文本")
        elif event_type == "wait-for":
            config["state"] = str(event.get("state") or "visible")
            append("wait-for", config, f"等待“{label}”显示")
        elif event_type == "assert":
            if event.get("text"):
                config["text"] = str(event["text"])
                append("assert", config, f"验证“{label}”包含指定文本")
            else:
                config["visible"] = bool(event.get("visible", True))
                append("assert", config, f"验证“{label}”已显示")

    def on_edit(source: dict[str, Any], raw_steps: str) -> None:
        steps[:] = edited_steps(raw_steps)

    def on_save(source: dict[str, Any], raw_steps: str) -> dict[str, str]:
        try:
            steps[:] = edited_steps(raw_steps)
            save_recipe()
            return {"saved": str(path)}
        except (TypeError, ValueError) as exc:
            return {"error": str(exc)}

    recorder: ActionRecorder | None = None

    def stop_recording(source: dict[str, Any]) -> dict[str, bool]:
        if recorder is not None:
            recorder.stop()
        return {"stopped": True}

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.pages[0] if context.pages else context.new_page()
        page.expose_binding("__browserPilotEdit", on_edit)
        page.expose_binding("__browserPilotSave", on_save)
        page.expose_binding("__browserPilotStop", stop_recording)
        page.add_init_script(EDITOR_SCRIPT)
        recorder = ActionRecorder(page).start(on_record)
        page.goto(url, wait_until="domcontentloaded")
        append_navigation(page.url)

        def on_domcontentloaded() -> None:
            render_steps()

        page.on("domcontentloaded", on_domcontentloaded)
        page.on(
            "framenavigated",
            lambda frame: append_navigation(frame.url) if frame == page.main_frame else None,
        )

        print(f"正在录制：{page.url}")
        print("编辑面板可停止录制、修改或删除步骤并保存；快捷键：Ctrl+Alt+Shift+E 提取文本，Ctrl+Alt+Shift+A 添加验证。")
        print("关闭浏览器窗口或按 Ctrl+C 保存配方。")
        import time

        deadline = time.monotonic() + stop_after if stop_after is not None else None
        try:
            while not page.is_closed() and (deadline is None or time.monotonic() < deadline):
                page.wait_for_timeout(100 if deadline is None else min(100, max(1, int((deadline - time.monotonic()) * 1000))))
        except KeyboardInterrupt:
            pass
        finally:
            save_browser_session(context, profile=profile)
            context.close()

    save_recipe()
    return {
        "recipe": str(path),
        "actions": [
            {
                "action": next(iter(step)),
                "description": next(iter(step.values())).get("description", ""),
            }
            for step in steps
        ],
        "screenshots": screenshots,
    }
