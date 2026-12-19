"""Export the current values of a page's form controls as JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session


_READ_FIELDS_SCRIPT = r"""() => {
  const cleanText = value => (value || '').replace(/\s+/g, ' ').trim();
  const labelText = label => {
    const copy = label.cloneNode(true);
    copy.querySelectorAll('input, select, textarea, button').forEach(node => node.remove());
    return cleanText(copy.textContent);
  };
  return [...document.querySelectorAll('input, textarea, select')]
    .filter(element => {
      const type = element.tagName === 'INPUT' ? element.type : '';
      if (['hidden', 'submit', 'reset', 'button', 'image'].includes(type)) return false;
      const rect = element.getBoundingClientRect();
      const visibility = getComputedStyle(element).visibility;
      return rect.width && rect.height && !['hidden', 'collapse'].includes(visibility);
    })
    .map(element => {
    const labelledBy = (element.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map(id => document.getElementById(id))
      .filter(Boolean)
      .map(node => cleanText(node.textContent))
      .filter(Boolean)
      .join(' ');
    const labels = [...(element.labels || [])].map(labelText).filter(Boolean).join(' ');
    const label = labelledBy || cleanText(element.getAttribute('aria-label')) || labels ||
      cleanText(element.getAttribute('placeholder')) ||
      cleanText(element.getAttribute('title')) || element.name || element.id || '未命名字段';
    const type = element.tagName === 'INPUT' ? element.type :
      element.tagName === 'SELECT' ? (element.multiple ? 'select-multiple' : 'select-one') :
      'textarea';
    const sensitiveField = /password|passwd|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential|authorization|ssn|social[_-]?security|credit[_-]?card|card[_-]?number|cc[_-]?(number|csc|exp)|one[_-]?time[_-]?code|\botp\b|密码|口令|密钥|令牌|授权|身份证号?|社会保障号|信用卡|银行卡号|验证码/i
      .test([
        element.name,
        element.id,
        element.getAttribute('autocomplete') || '',
        label,
        element.getAttribute('placeholder') || '',
        element.getAttribute('title') || '',
      ].join(' '));
    let value;
    if (type === 'password' || sensitiveField) {
      value = '[已隐藏]';
    } else if (element.tagName === 'SELECT' && element.multiple) {
      value = [...element.selectedOptions].map(option => option.value);
    } else if (element.tagName === 'INPUT' && ['checkbox', 'radio'].includes(type)) {
      value = element.checked;
    } else {
      value = element.value;
    }
    return {label, name: element.name || '', type, value};
    });
}"""


def run_form_json_export(
    url: str,
    *,
    out: str | Path = "results/forms.json",
    headed: bool = False,
    profile: str | Path | None = None,
) -> dict[str, Any]:
    output_path = Path(out).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        try:
            page = context.new_page()
            response = page.goto(url, wait_until="load")
            if response is not None and response.status >= 400:
                raise ValueError(f"网页返回 HTTP {response.status}")

            result: dict[str, Any] = {
                "url": page.url,
                "title": page.title().strip() or "（无标题网页）",
                "fields": page.evaluate(_READ_FIELDS_SCRIPT),
            }
            output_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return result
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()
