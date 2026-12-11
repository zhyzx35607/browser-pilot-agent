"""Read visible form controls and locate their live DOM elements with Playwright."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Frame, Page


_SCAN_SCRIPT = r"""nextId => {
  const key = '__browserPilotFormMapFields';
  const state = window[key] ||= {
    nodes: new Map(),
    ids: new WeakMap()
  };
  const fields = [];
  const selector = 'input, select, textarea, [contenteditable="true"], [contenteditable=""]';
  const cleanText = value => (value || '').replace(/\s+/g, ' ').trim();
  const labelText = label => {
    const copy = label.cloneNode(true);
    copy.querySelectorAll('input, select, textarea, button').forEach(node => node.remove());
    return cleanText(copy.textContent);
  };
  const scanRoot = root => {
    for (const element of root.querySelectorAll('*')) {
      if (element.closest('[data-browser-pilot-form-map]')) continue;
      if (element.shadowRoot) scanRoot(element.shadowRoot);
      if (!element.matches(selector)) continue;
      const type = element.tagName === 'INPUT' ? element.type :
        element.tagName === 'SELECT' ? (element.multiple ? 'select-multiple' : 'select-one') :
        element.tagName === 'TEXTAREA' ? 'textarea' : 'contenteditable';
      if (['hidden', 'submit', 'reset', 'button', 'image'].includes(type)) continue;
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      if (!rect.width || !rect.height || ['hidden', 'collapse'].includes(style.visibility)) continue;
      const labelledBy = (element.getAttribute('aria-labelledby') || '').split(/\s+/)
        .map(id => root.getElementById(id))
        .filter(Boolean)
        .map(node => cleanText(node.textContent))
        .join(' ');
      const labels = [...(element.labels || [])].map(labelText).filter(Boolean).join(' ');
      const label = labelledBy || cleanText(element.getAttribute('aria-label')) || labels ||
        cleanText(element.getAttribute('placeholder')) || cleanText(element.getAttribute('title')) ||
        element.getAttribute('name') || element.id || '未命名字段';
      let id = state.ids.get(element);
      if (!id) {
        id = `field-${nextId++}`;
        state.ids.set(element, id);
      }
      state.nodes.set(id, element);
      fields.push({
        id,
        label,
        type,
        tag: element.tagName.toLowerCase(),
        name: element.getAttribute('name') || '',
        required: Boolean(element.required || element.getAttribute('aria-required') === 'true'),
        disabled: element.matches(':disabled') || element.getAttribute('aria-disabled') === 'true',
        position: {
          x: Math.round(rect.left + window.scrollX),
          y: Math.round(rect.top + window.scrollY),
          width: Math.round(rect.width),
          height: Math.round(rect.height)
        }
      });
    }
  };
  scanRoot(document);
  for (const [id, element] of state.nodes) {
    if (!element.isConnected) state.nodes.delete(id);
  }
  return {fields, nextId};
}"""


_LOCATE_SCRIPT = r"""id => {
  const state = window.__browserPilotFormMapFields;
  const element = state?.nodes.get(id);
  if (!element?.isConnected) return null;
  const style = getComputedStyle(element);
  if (!element.getClientRects().length || ['hidden', 'collapse'].includes(style.visibility)) {
    throw new Error('字段当前不可见，请重新生成字段地图');
  }
  state.restoreHighlight?.();
  element.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
  const outline = element.style.getPropertyValue('outline');
  const outlinePriority = element.style.getPropertyPriority('outline');
  const offset = element.style.getPropertyValue('outline-offset');
  const offsetPriority = element.style.getPropertyPriority('outline-offset');
  element.style.setProperty('outline', '3px solid #f59e0b', 'important');
  element.style.setProperty('outline-offset', '4px', 'important');
  element.setAttribute('data-browser-pilot-form-map-highlight', 'true');
  const timer = setTimeout(() => state.restoreHighlight?.(), 3000);
  state.restoreHighlight = () => {
    clearTimeout(timer);
    element.style.setProperty('outline', outline, outlinePriority);
    element.style.setProperty('outline-offset', offset, offsetPriority);
    element.removeAttribute('data-browser-pilot-form-map-highlight');
    state.restoreHighlight = null;
  };
  const rect = element.getBoundingClientRect();
  return {
    id,
    position: {
      x: Math.round(rect.left + window.scrollX),
      y: Math.round(rect.top + window.scrollY),
      width: Math.round(rect.width),
      height: Math.round(rect.height)
    }
  };
}"""


def _frame_is_visible(frame: Frame) -> bool:
    """Check every iframe host, including hosts outside the current document."""
    while frame.parent_frame is not None:
        if frame.is_detached() or not frame.frame_element().is_visible():
            return False
        frame = frame.parent_frame
    return not frame.is_detached()


def scan_fields(page: Page) -> list[dict[str, Any]]:
    """List visible controls across frames and open shadow roots without reading values.

    Positions use each frame's document coordinates. IDs keep referring to the same
    live element when the current document is scanned again.
    """
    fields: list[dict[str, Any]] = []
    next_id = page.evaluate("() => window.__browserPilotFormMapNextId || 1")
    for index, frame in enumerate(page.frames):
        if not _frame_is_visible(frame):
            continue
        scanned = frame.evaluate(_SCAN_SCRIPT, next_id)
        next_id = scanned["nextId"]
        for field in scanned["fields"]:
            field.update(frame_index=index, frame_url=frame.url)
            fields.append(field)
    page.evaluate("nextId => { window.__browserPilotFormMapNextId = nextId; }", next_id)
    return fields


def locate_field(page: Page, field_id: str) -> dict[str, Any]:
    """Scroll a scanned control into view and highlight it for three seconds."""
    for index, frame in enumerate(page.frames):
        if not _frame_is_visible(frame):
            continue
        result = frame.evaluate(_LOCATE_SCRIPT, field_id)
        if result is not None:
            result.update(frame_index=index, frame_url=frame.url)
            return result
    raise ValueError("字段已移除或页面已更新，请重新生成字段地图")
