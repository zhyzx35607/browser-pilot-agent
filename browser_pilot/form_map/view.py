"""Show a clickable field map beside the current page."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .scanner import locate_field, scan_fields


def show_form_map(
    page: Page, fields: list[dict[str, Any]], *, profile: str | Path | None = None
) -> None:
    """Mount the map while the caller keeps the Playwright session running."""
    binding_name = "__browserPilotFormMapAction"
    if page.evaluate("name => typeof window[name] !== 'function'", binding_name):
        studio: Page | None = None

        def on_action(source: dict[str, Any], action: str, field_id: str = "") -> Any:
            nonlocal studio
            try:
                if action == "templates":
                    if source["frame"] != page.main_frame:
                        return {"error": "请从主页面打开填表模板。"}
                    if studio is None or studio.is_closed():
                        from ..form_templates.store import FormTemplateStore
                        from ..form_templates.studio import open_studio

                        studio = open_studio(page, FormTemplateStore(profile))
                    studio.bring_to_front()
                    return {}
                if action == "refresh":
                    return {"fields": scan_fields(page)}
                if action == "locate":
                    return locate_field(page, field_id)
                return {"error": "不支持的字段地图操作。"}
            except (ValueError, PlaywrightError) as exc:
                return {"error": f"操作失败，请刷新地图后重试。{exc}"}

        page.expose_binding(binding_name, on_action)
    page.evaluate(_VIEW_SCRIPT, fields)


_VIEW_SCRIPT = r"""
fields => {
  document.querySelector('[data-browser-pilot-form-map]')?.remove();
  const host = document.createElement('div');
  host.setAttribute('data-browser-pilot-form-map', '');
  const shadow = host.attachShadow({mode: 'open'});
  shadow.innerHTML = `
    <style>
      :host { all: initial; }
      * { box-sizing: border-box; }
      aside {
        position: fixed; top: 16px; right: 16px; z-index: 2147483647;
        display: flex; flex-direction: column; width: min(360px, calc(100vw - 32px));
        max-height: calc(100vh - 32px); color: #172033; background: #fff;
        border: 1px solid #cbd5e1; border-radius: 12px;
        box-shadow: 0 12px 40px #0f172a30; font: 14px/1.5 system-ui, sans-serif;
      }
      header { display: flex; align-items: center; gap: 8px; padding: 14px;
        border-bottom: 1px solid #e2e8f0; }
      h2 { margin: 0 auto 0 0; font-size: 17px; }
      button, input { font: inherit; }
      button { cursor: pointer; }
      header button { padding: 4px 8px; color: #334155; background: #f8fafc;
        border: 1px solid #cbd5e1; border-radius: 6px; }
      header button:hover { background: #e2e8f0; }
      #templates { color: #1d4ed8; background: #eff6ff; border-color: #93c5fd; }
      button:focus-visible, input:focus-visible { outline: 3px solid #2563eb; outline-offset: 2px; }
      #filter { margin: 12px 14px 0; min-height: 36px; width: calc(100% - 28px);
        padding: 6px 10px; color: #172033; background: #fff;
        border: 1px solid #cbd5e1; border-radius: 7px; }
      #count { margin: 8px 14px; color: #64748b; font-size: 12px; }
      #fields { overflow: auto; margin: 0; padding: 0 8px 8px; list-style: none; }
      .field { display: block; width: 100%; margin: 0 0 6px; padding: 10px;
        color: #172033; background: #f8fafc; border: 1px solid #e2e8f0;
        border-radius: 8px; text-align: left; overflow-wrap: anywhere; }
      .field:hover { background: #eff6ff; border-color: #93c5fd; }
      .field[aria-current='true'] { background: #eff6ff; border-color: #2563eb; }
      .label { display: block; font-weight: 600; }
      .meta, .position { display: block; color: #475569; font-size: 12px; margin-top: 3px; }
      #status { margin: 0; padding: 10px 14px; border-top: 1px solid #e2e8f0;
        color: #475569; font-size: 12px; }
      .empty { margin: 12px 6px; color: #64748b; }
    </style>
    <aside aria-label="表单字段地图">
      <header><h2>表单字段地图</h2>
        <button id="templates" type="button">填表模板</button>
        <button id="refresh" type="button">刷新地图</button>
        <button id="close" type="button" aria-label="关闭地图">关闭</button></header>
      <input id="filter" type="search" aria-label="筛选表单字段" placeholder="按标签、类型或名称筛选">
      <p id="count"></p>
      <ul id="fields"></ul>
      <p id="status" role="status">点击字段可滚动定位并高亮控件</p>
    </aside>`;
  const list = shadow.querySelector('#fields');
  const count = shadow.querySelector('#count');
  const status = shadow.querySelector('#status');
  const filter = shadow.querySelector('#filter');
  let selectedId = null;

  function render() {
    const query = filter.value.trim().toLocaleLowerCase();
    const visibleFields = fields.filter(field =>
      [field.label, field.type, field.name, field.id].join(' ').toLocaleLowerCase().includes(query)
    );
    count.textContent = query
      ? `显示 ${visibleFields.length} / ${fields.length} 个字段`
      : `共 ${fields.length} 个字段`;
    list.replaceChildren();
    if (!visibleFields.length) {
      const empty = document.createElement('li');
      empty.className = 'empty';
      empty.textContent = fields.length ? '没有匹配的字段' : '当前页面没有可见的表单字段';
      list.append(empty);
    }
    for (const field of visibleFields) {
      const row = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'field';
      button.dataset.fieldId = field.id;
      button.setAttribute('aria-current', String(field.id === selectedId));
      const label = document.createElement('span');
      label.className = 'label';
      label.textContent = field.label;
      const meta = document.createElement('span');
      meta.className = 'meta';
      meta.textContent = `类型 ${field.type} · ${field.required ? '必填' : '选填'}`
        + (field.disabled ? ' · 已禁用' : '');
      const position = document.createElement('span');
      position.className = 'position';
      position.textContent = `页面位置 x ${Math.round(field.position.x)} · y ${Math.round(field.position.y)}`
        + (field.frame_index ? ` · 子框架 ${field.frame_index}` : '');
      button.append(label, meta, position);
      button.addEventListener('click', async () => {
        status.textContent = `正在定位「${field.label}」`;
        try {
          const result = await window.__browserPilotFormMapAction('locate', field.id);
          if (result.error) {
            status.textContent = result.error;
            return;
          }
          selectedId = field.id;
          field.position = result.position;
          render();
          status.textContent = `已定位并高亮「${field.label}」`;
        } catch (error) {
          status.textContent = `定位失败，请刷新地图后重试。${error.message}`;
        }
      });
      row.append(button);
      list.append(row);
    }
  }

  filter.addEventListener('input', render);
  shadow.querySelector('#close').addEventListener('click', () => host.remove());
  shadow.querySelector('#templates').addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const result = await window.__browserPilotFormMapAction('templates');
      status.textContent = result.error || '已在独立标签页打开填表模板';
    } catch (error) {
      status.textContent = `打开填表模板失败。${error.message}`;
    } finally {
      button.disabled = false;
    }
  });
  shadow.querySelector('#refresh').addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true;
    status.textContent = '正在扫描当前页面';
    try {
      const result = await window.__browserPilotFormMapAction('refresh');
      if (result.error) {
        status.textContent = result.error;
        return;
      }
      fields = result.fields;
      selectedId = null;
      render();
      status.textContent = '字段地图已更新';
    } catch (error) {
      status.textContent = `刷新失败。${error.message}`;
    } finally {
      button.disabled = false;
    }
  });
  (document.body || document.documentElement).append(host);
  render();
}
"""
