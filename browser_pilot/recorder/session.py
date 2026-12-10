"""Run a headed Playwright session and record interactions as recipe steps."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from .serialization import serialize_recipe
from .studio import EDITOR_SCRIPT, edited_steps

_CAPTURE_SCRIPT = r"""
(() => {
  if (window.top !== window || window.__browserPilotRecorderInstalled) return;
  window.__browserPilotRecorderInstalled = true;

  const cssString = value => JSON.stringify(String(value));
  const tagName = element => element.tagName.toLowerCase();
  const countMatches = selector => {
    try { return document.querySelectorAll(selector).length; }
    catch (_) { return 0; }
  };

  function cssPath(element) {
    const parts = [];
    let current = element;
    while (current && current.nodeType === Node.ELEMENT_NODE) {
      if (current.id) {
        parts.unshift(`[id=${cssString(current.id)}]`);
        break;
      }
      const tag = tagName(current);
      let index = 1;
      for (let sibling = current.previousElementSibling; sibling; sibling = sibling.previousElementSibling) {
        if (sibling.tagName === current.tagName) index += 1;
      }
      parts.unshift(`${tag}:nth-of-type(${index})`);
      current = current.parentElement;
    }
    return parts.join(" > ");
  }

  function selectorInfo(element) {
    const tag = tagName(element);
    const candidates = [];
    const add = selector => {
      if (selector && !candidates.includes(selector)) candidates.push(selector);
    };

    const testId = element.getAttribute("data-testid");
    if (testId) add(`[data-testid=${cssString(testId)}]`);
    if (element.id) add(`[id=${cssString(element.id)}]`);

    const name = element.getAttribute("name");
    if (name) add(`${tag}[name=${cssString(name)}]`);
    const ariaLabel = element.getAttribute("aria-label");
    if (ariaLabel) add(`${tag}[aria-label=${cssString(ariaLabel)}]`);
    const placeholder = element.getAttribute("placeholder");
    if (placeholder) add(`${tag}[placeholder=${cssString(placeholder)}]`);
    const title = element.getAttribute("title");
    if (title) add(`${tag}[title=${cssString(title)}]`);

    const label = (element.labels && Array.from(element.labels)
      .map(item => item.innerText.trim()).find(Boolean)) || "";
    if (label) add(`${tag}:has-text(${cssString(label)})`);

    const text = (element.innerText || element.value || "").trim().replace(/\s+/g, " ");
    if (text && text.length <= 80 && /^(button|a)$/.test(tag)) {
      add(`${tag}:has-text(${cssString(text)})`);
    }

    add(cssPath(element));
    const unique = candidates.filter(selector => countMatches(selector) === 1);
    const ordered = unique.length ? unique : candidates;
    return {
      selector: ordered[0] || tag,
      candidates: ordered.slice(0, 4),
      label: ariaLabel || label || placeholder || title || text || name || tag,
      tag,
    };
  }

  function targetFor(event) {
    const element = event.target instanceof Element ? event.target : null;
    if (!element) return null;
    if (event.type === "click") {
      return element.closest('button, a, input[type="submit"], input[type="button"], [role="button"], [onclick]') || element;
    }
    return element;
  }

  function send(type, element, extra = {}) {
    if (!element || typeof window.__browserPilotRecord !== "function") return;
    const info = selectorInfo(element);
    window.__browserPilotRecord({
      type,
      selector: info.selector,
      selector_candidates: info.candidates,
      label: info.label,
      tag: info.tag,
      ...extra,
    });
  }

  const isStudioEvent = event => event.composedPath().some(target =>
    target instanceof Element && target.hasAttribute("data-browser-pilot-studio")
  );

  document.addEventListener("click", event => {
    if (isStudioEvent(event) || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    send("click", targetFor(event));
  }, true);

  document.addEventListener("change", event => {
    if (isStudioEvent(event)) return;
    const element = targetFor(event);
    if (!element) return;
    if (element instanceof HTMLSelectElement) {
      const values = Array.from(element.selectedOptions).map(option => option.value);
      send("select", element, { value: element.multiple ? values : (values[0] || "") });
      return;
    }
    if (!(element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) && !element.isContentEditable) return;
    if (element instanceof HTMLInputElement && ["password", "file", "hidden"].includes(element.type)) return;
    send("fill", element, { value: element.isContentEditable ? element.innerText : element.value });
  }, true);

  let hovered = null;
  document.addEventListener("pointerover", event => {
    if (event.target instanceof Element) hovered = event.target;
  }, true);

  document.addEventListener("keydown", event => {
    if (isStudioEvent(event)) return;
    if (!event.ctrlKey || !event.shiftKey || event.altKey || event.metaKey) return;
    const key = event.key.toLowerCase();
    if (!["s", "w", "a", "e"].includes(key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (key === "s") {
      window.__browserPilotRecord({ type: "screenshot" });
      return;
    }
    const active = document.activeElement instanceof Element && document.activeElement !== document.body
      ? document.activeElement
      : hovered;
    if (!active) return;
    if (key === "w") {
      send("wait-for", active, { state: "visible" });
    } else if (key === "e") {
      send("extract", active);
    } else {
      const text = (active.innerText || active.value || "").trim().replace(/\s+/g, " ").slice(0, 300);
      send("assert", active, text ? { text } : { visible: true });
    }
  }, true);

  let currentUrl = location.href;
  const reportUrlChange = () => {
    if (location.href === currentUrl) return;
    currentUrl = location.href;
    window.__browserPilotRecord({ type: "navigate", url: currentUrl });
  };
  for (const method of ["pushState", "replaceState"]) {
    const original = history[method];
    history[method] = function(...args) {
      const result = original.apply(this, args);
      reportUrlChange();
      return result;
    };
  }
  window.addEventListener("popstate", reportUrlChange);
  window.addEventListener("hashchange", reportUrlChange);
})();
"""


def capture_session(
    url: str,
    output_path: str | Path,
    headed: bool = True,
    stop_after: float | None = None,
    recipe_name: str | None = None,
) -> dict[str, Any]:
    """Open a headed browser, record interactions, and save the recipe on close.

    The in-page editor shows and saves recorded steps. Ctrl+Shift+S captures a
    screenshot, Ctrl+Shift+W records a visible-element wait, Ctrl+Shift+A
    records an assertion, and Ctrl+Shift+E extracts text from the active or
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
                temporary_file.write(serialize_recipe(recipe_name, steps))
            temporary_path.chmod(0o600)
            temporary_path.replace(path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def on_record(source: dict[str, Any], event: dict[str, Any]) -> None:
        nonlocal screenshot_number
        frame = source.get("frame")
        if frame is not None and not frame.is_detached and frame != page.main_frame:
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

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        page = browser.new_page()
        page.expose_binding("__browserPilotRecord", on_record)
        page.expose_binding("__browserPilotEdit", on_edit)
        page.expose_binding("__browserPilotSave", on_save)
        page.add_init_script(_CAPTURE_SCRIPT)
        page.add_init_script(EDITOR_SCRIPT)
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
        print("编辑面板可修改或删除步骤并保存；快捷键：Ctrl+Shift+E 提取文本，Ctrl+Shift+A 添加验证。")
        print("关闭浏览器窗口或按 Ctrl+C 保存配方。")
        import time

        deadline = time.monotonic() + stop_after if stop_after is not None else None
        try:
            while not page.is_closed() and (deadline is None or time.monotonic() < deadline):
                page.wait_for_timeout(100 if deadline is None else min(100, max(1, int((deadline - time.monotonic()) * 1000))))
        except KeyboardInterrupt:
            pass
        finally:
            browser.close()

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
