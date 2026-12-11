"""Capture common user actions from an existing Playwright page."""

from __future__ import annotations

from typing import Any, Callable

_BINDING = "__browserPilotRecord"

_CAPTURE_SCRIPT = r"""
(() => {
  if (window.top !== window || window.__browserPilotRecorderInstalled) return;
  window.__browserPilotRecorderInstalled = true;
  window.__browserPilotRecorderActive = true;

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
      let index = 1;
      for (let sibling = current.previousElementSibling; sibling; sibling = sibling.previousElementSibling) {
        if (sibling.tagName === current.tagName) index += 1;
      }
      parts.unshift(`${tagName(current)}:nth-of-type(${index})`);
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
      label: element.getAttribute("aria-label") || label || placeholder || title || text || name || tag,
    };
  }

  const isRecorderUi = event => event.composedPath().some(target =>
    target instanceof Element && target.hasAttribute("data-browser-pilot-studio")
  );
  const send = (type, element, extra = {}) => {
    if (!window.__browserPilotRecorderActive || !element || typeof window.__browserPilotRecord !== "function") return;
    const info = selectorInfo(element);
    window.__browserPilotRecord({
      type, selector: info.selector, selector_candidates: info.candidates, label: info.label, ...extra,
    });
  };
  const sendPageAction = (type, extra = {}) => {
    if (!window.__browserPilotRecorderActive || typeof window.__browserPilotRecord !== "function") return;
    window.__browserPilotRecord({ type, ...extra });
  };
  const clickTarget = event => {
    const element = event.target instanceof Element ? event.target : null;
    return element && (element.closest('button, a, input[type="submit"], input[type="button"], [role="button"], [onclick]') || element);
  };

  let hoveredElement = null;
  document.addEventListener("mouseover", event => {
    if (isRecorderUi(event)) return;
    hoveredElement = event.target instanceof Element ? event.target : null;
  }, true);

  const shortcutTarget = () => {
    const active = document.activeElement;
    if (active instanceof Element && active !== document.body && active !== document.documentElement) {
      return active;
    }
    return hoveredElement && hoveredElement.isConnected ? hoveredElement : null;
  };

  document.addEventListener("keydown", event => {
    if (isRecorderUi(event) || !event.ctrlKey || !event.altKey || !event.shiftKey || event.metaKey || event.repeat) return;
    const key = event.key.toLowerCase();
    const action = { s: "screenshot", w: "wait-for", a: "assert", e: "extract" }[key];
    if (!action) return;

    event.preventDefault();
    event.stopImmediatePropagation();
    if (action === "screenshot") {
      sendPageAction(action, { full_page: true });
      return;
    }

    const element = shortcutTarget();
    if (!element) return;
    if (action === "wait-for") send(action, element, { state: "visible" });
    else if (action === "assert") send(action, element, { visible: true });
    else send(action, element);
  }, true);

  document.addEventListener("click", event => {
    if (isRecorderUi(event) || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    send("click", clickTarget(event));
  }, true);

  const pendingInputs = new WeakMap();
  const isTextInput = element => {
    if (element instanceof HTMLTextAreaElement || element.isContentEditable) return true;
    if (!(element instanceof HTMLInputElement)) return false;
    return !["password", "file", "hidden", "checkbox", "radio", "submit", "button", "reset"].includes(element.type);
  };
  const recordFill = element => {
    const value = element.isContentEditable ? element.innerText : element.value;
    const pending = pendingInputs.get(element) || {};
    if (pending.timer) clearTimeout(pending.timer);
    if (pending.last === value) return;
    pendingInputs.set(element, { last: value });
    send("fill", element, { value });
  };
  document.addEventListener("input", event => {
    if (isRecorderUi(event) || !isTextInput(event.target)) return;
    const element = event.target;
    const previous = pendingInputs.get(element) || {};
    if (previous.timer) clearTimeout(previous.timer);
    pendingInputs.set(element, {
      ...previous,
      timer: setTimeout(() => recordFill(element), 400),
    });
  }, true);
  document.addEventListener("focusout", event => {
    if (!isRecorderUi(event) && isTextInput(event.target)) recordFill(event.target);
  }, true);
  document.addEventListener("change", event => {
    if (isRecorderUi(event)) return;
    const element = event.target;
    if (element instanceof HTMLSelectElement) {
      const values = Array.from(element.selectedOptions).map(option => option.value);
      send("select", element, { value: element.multiple ? values : (values[0] || "") });
    } else if (isTextInput(element)) {
      recordFill(element);
    }
  }, true);

  let currentUrl = location.href;
  const reportUrlChange = () => {
    if (!window.__browserPilotRecorderActive || location.href === currentUrl) return;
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


class ActionRecorder:
    """Attach the shared capture script to an existing Playwright page.

    ``start`` receives raw action events through ``on_action(source, event)``.
    The caller owns step conversion, editing, and saving, so the same capture
    layer can power both the interactive recipe recorder and other sessions.
    """

    def __init__(self, page: Any) -> None:
        self.page = page
        self.running = False
        self._on_action: Callable[[dict[str, Any], dict[str, Any]], Any] | None = None
        self._binding_added = False
        self._scripts_added = False
        self._navigation_listener_added = False
        self._last_url = ""

    def start(
        self, on_action: Callable[[dict[str, Any], dict[str, Any]], Any]
    ) -> "ActionRecorder":
        """Start capture and forward each event to ``on_action``."""
        self._on_action = on_action
        self.running = True
        self._last_url = self.page.url
        if not self._binding_added:
            self.page.expose_binding(_BINDING, self._handle_action)
            self._binding_added = True
        if not self._scripts_added:
            self.page.add_init_script(_CAPTURE_SCRIPT)
            self._scripts_added = True
        if not self._navigation_listener_added:
            self.page.on("framenavigated", self._on_frame_navigated)
            self._navigation_listener_added = True
        self.page.evaluate(_CAPTURE_SCRIPT)
        self.page.evaluate("window.__browserPilotRecorderActive = true")
        return self

    def stop(self) -> None:
        """Stop forwarding events; future page loads remain inactive in Python."""
        self.running = False
        try:
            self.page.evaluate("window.__browserPilotRecorderActive = false")
        except Exception:
            # A navigation or closed page may make the current document unavailable.
            pass

    def _handle_action(self, source: dict[str, Any], event: dict[str, Any]) -> None:
        if not self.running or self._on_action is None:
            return
        frame = source.get("frame")
        if frame is not None and (frame.is_detached() or frame != self.page.main_frame):
            return
        if event.get("type") == "navigate":
            url = str(event.get("url") or "")
            if not url or url == self._last_url:
                return
            self._last_url = url
        self._on_action(source, event)

    def _on_frame_navigated(self, frame: Any) -> None:
        if not self.running or frame != self.page.main_frame:
            return
        url = str(frame.url or "")
        if not url or url == self._last_url:
            return
        self._last_url = url
        if self._on_action is not None:
            self._on_action({"frame": frame}, {"type": "navigate", "url": url})
