"""Small in-page editor for recipes captured by the headed recorder."""

from __future__ import annotations

from typing import Any


EDITOR_SCRIPT = r"""
(() => {
  if (window.top !== window || window.__browserPilotStudioInstalled) return;
  window.__browserPilotStudioInstalled = true;
  let steps = [];

  const labels = {
    navigate: "打开页面", fill: "填写", select: "选择", click: "点击",
    extract: "提取文本", assert: "验证", "wait-for": "等待",
    screenshot: "截图",
  };

  function readRows() {
    return Array.from(list.querySelectorAll("textarea")).map(area => {
      const item = JSON.parse(area.value);
      if (!item || typeof item !== "object" || Array.isArray(item) || Object.keys(item).length !== 1) {
        throw new Error("每步必须是只包含一个操作的 JSON 对象");
      }
      return item;
    });
  }

  function operationName(step) {
    return Object.keys(step)[0] || "步骤";
  }

  function render(nextSteps) {
    steps = Array.isArray(nextSteps) ? nextSteps : [];
    list.replaceChildren();
    if (!steps.length) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "尚无步骤。直接操作页面，或按 Ctrl+Alt+Shift+E 提取悬停元素的文本。";
      list.append(empty);
      count.textContent = "0 步";
      return;
    }
    count.textContent = `${steps.length} 步`;
    steps.forEach((step, index) => {
      const row = document.createElement("section");
      row.className = "step";
      const heading = document.createElement("div");
      heading.className = "heading";
      const title = document.createElement("strong");
      const action = operationName(step);
      title.textContent = `${index + 1}. ${labels[action] || action}`;
      const remove = document.createElement("button");
      remove.className = "remove";
      remove.type = "button";
      remove.textContent = "删除";
      remove.setAttribute("aria-label", `删除第 ${index + 1} 步`);
      remove.addEventListener("click", () => {
        try {
          const current = readRows();
          current.splice(index, 1);
          render(current);
          window.__browserPilotEdit(JSON.stringify(current));
          status.textContent = "步骤已更新";
        } catch (error) {
          status.textContent = error.message;
        }
      });
      heading.append(title, remove);
      const area = document.createElement("textarea");
      area.spellcheck = false;
      area.setAttribute("aria-label", `编辑第 ${index + 1} 步 JSON`);
      area.value = JSON.stringify(step, null, 2);
      area.addEventListener("change", () => {
        try {
          const current = readRows();
          steps = current;
          window.__browserPilotEdit(JSON.stringify(current));
          title.textContent = `${index + 1}. ${labels[operationName(current[index])] || operationName(current[index])}`;
          area.removeAttribute("aria-invalid");
          status.textContent = "步骤已更新";
        } catch (error) {
          area.setAttribute("aria-invalid", "true");
          status.textContent = `JSON 格式错误：${error.message}`;
        }
      });
      row.append(heading, area);
      list.append(row);
    });
  }

  const host = document.createElement("div");
  host.setAttribute("data-browser-pilot-studio", "");
  const shadow = host.attachShadow({ mode: "open" });
  shadow.innerHTML = `
    <style>
      :host { all: initial; }
      * { box-sizing: border-box; }
      aside { position: fixed; z-index: 2147483647; top: 12px; right: 12px; width: 360px;
        max-height: calc(100vh - 24px); display: flex; flex-direction: column; color: #f8fafc;
        background: #172033; border: 1px solid #53627c; border-radius: 12px;
        box-shadow: 0 8px 30px #0008; font: 13px/1.45 system-ui, sans-serif; }
      header { padding: 11px 13px 8px; display: flex; justify-content: space-between; gap: 8px;
        align-items: center; border-bottom: 1px solid #3b4961; }
      header strong { font-size: 15px; }
      .heading-meta { display: flex; align-items: center; gap: 8px; }
      #count { color: #a8bedc; white-space: nowrap; }
      #recording { color: #86efac; font-size: 11px; white-space: nowrap; }
      #recording.stopped { color: #cbd5e1; }
      .help { margin: 8px 13px; color: #c3ccda; }
      #list { overflow: auto; padding: 0 9px; }
      .empty { padding: 8px 5px; color: #c3ccda; }
      .step { border: 1px solid #3b4961; border-radius: 8px; margin: 7px 0; padding: 7px; }
      .heading { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
      textarea { display: block; resize: vertical; width: 100%; min-height: 74px; max-height: 180px;
        padding: 7px; color: #e2e8f0; background: #0d1422; border: 1px solid #55647d;
        border-radius: 5px; font: 11px/1.4 ui-monospace, monospace; }
      textarea[aria-invalid="true"] { border-color: #fb7185; }
      button { cursor: pointer; color: #f8fafc; background: #33445f; border: 1px solid #62738d;
        border-radius: 5px; padding: 4px 8px; font: inherit; }
      button:hover { background: #465b7b; }
      .remove { padding: 2px 7px; color: #fecaca; }
      footer { padding: 9px 12px 11px; border-top: 1px solid #3b4961; }
      .actions { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
      footer button { width: 100%; color: white; background: #16734b; border-color: #20a266;
        padding: 7px; font-weight: 600; }
      footer button.stop { color: #f8fafc; background: #33445f; border-color: #62738d;
        font-weight: 500; }
      footer button:disabled { cursor: default; opacity: .7; }
      #status { min-height: 18px; padding-top: 5px; color: #b9c9dd; }
    </style>
    <aside aria-label="配方步骤编辑器">
      <header><strong>Browser Pilot · 操作配方</strong><span class="heading-meta">
        <span id="recording" role="status">正在录制</span><span id="count">0 步</span></span></header>
      <p class="help">直接操作页面可录制跳转、点击、输入和选择。Ctrl+Alt+Shift+S 截图，Ctrl+Alt+Shift+W 添加等待，Ctrl+Alt+Shift+A 添加验证，Ctrl+Alt+Shift+E 提取悬停元素的文本。可在下方编辑步骤中的选择器和值。</p>
      <div id="list"></div>
      <footer><div class="actions"><button class="stop" id="stop" type="button">停止录制</button>
        <button id="save" type="button">保存配方</button></div>
        <div id="status" role="status">步骤会在退出时自动保存</div></footer>
    </aside>`;
  const list = shadow.querySelector("#list");
  const count = shadow.querySelector("#count");
  const status = shadow.querySelector("#status");
  const recording = shadow.querySelector("#recording");
  shadow.querySelector("#stop").addEventListener("click", async event => {
    try {
      await window.__browserPilotStop();
      event.currentTarget.disabled = true;
      recording.textContent = "已停止";
      recording.classList.add("stopped");
      status.textContent = "录制已停止；可继续编辑并保存配方";
    } catch (error) {
      status.textContent = `停止录制失败：${error.message}`;
    }
  });
  shadow.querySelector("#save").addEventListener("click", async () => {
    try {
      const current = readRows();
      steps = current;
      const result = await window.__browserPilotSave(JSON.stringify(current));
      status.textContent = result && result.error
        ? `保存失败：${result.error}`
        : `配方已保存${result && result.saved ? `：${result.saved}` : ""}`;
    } catch (error) {
      status.textContent = `无法保存：${error.message}`;
    }
  });

  const mount = () => {
    if (!document.body || !host.isConnected) {
      if (document.body && !host.isConnected) document.body.append(host);
      else document.addEventListener("DOMContentLoaded", mount, { once: true });
    }
  };
  mount();
  window.__browserPilotRenderSteps = render;
  window.__browserPilotReadSteps = () => JSON.stringify(readRows());
})();
"""


def edited_steps(raw: str) -> list[dict[str, Any]]:
    """Decode the JSON payload sent by the in-page step editor."""
    import json

    value = json.loads(raw)
    if not isinstance(value, list):
        raise ValueError("步骤列表必须是 JSON 数组")
    for index, step in enumerate(value, start=1):
        if not isinstance(step, dict) or len(step) != 1:
            raise ValueError(f"第 {index} 步必须是只包含一个操作的 JSON 对象")
    return value

