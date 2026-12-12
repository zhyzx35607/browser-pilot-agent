"""Open a local template editor separate from the form being filled."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .command import _navigate
from .mapping import collect_fields, fill_fields, preview_fields
from .store import FormTemplateStore


def open_studio(target: Page, store: FormTemplateStore, name: str | None = None) -> Page:
    """Edit saved templates and apply drafts only to the associated target tab."""
    def load(selected: str | None) -> dict[str, Any]:
        if selected:
            return store.get(selected)
        return {"name": "", "url": target.url, "fields": collect_fields(target)}

    template = load(name)
    studio = target.context.new_page()

    def on_action(source: dict[str, Any], action: str, data: dict[str, Any]) -> dict[str, Any]:
        nonlocal template
        if source["frame"] != studio.main_frame or studio.url != "about:blank":
            return {"error": "请从填表模板编辑器执行操作。"}
        try:
            selected = template["name"]
            if action == "load":
                template = load(data["name"])
            elif action == "copy":
                template = store.copy(selected, data["name"])
            elif action == "delete":
                store.delete(selected)
                template = load(None)
            elif action == "focus":
                target.bring_to_front()
                return {}
            elif action in {"save", "preview", "fill"}:
                url = data["url"].strip()
                fields = [
                    {**field, "value": edit["value"], "skip": edit["skip"]}
                    for field, edit in zip(template["fields"], data["edits"], strict=True)
                ]
                if action == "save":
                    if selected:
                        template = store.edit(selected, fields, url=url)
                    else:
                        template = store.create(data["name"], url, fields)
                else:
                    if url != target.url:
                        _navigate(target, url)
                    execute = preview_fields if action == "preview" else fill_fields
                    results = execute(target, fields)
                    return {
                        "url": target.url,
                        "results": [
                            {**result, "index": index}
                            for index, result in enumerate(results)
                        ],
                    }
            else:
                return {"error": "未知的模板操作。"}
            return {"template": template, "names": store.list()}
        except (KeyError, OSError, ValueError, PlaywrightError) as exc:
            return {"error": f"操作失败：{exc}"}

    studio.expose_binding("__browserPilotTemplateAction", on_action)
    studio.set_content(Path(__file__).with_name("studio.html").read_text(encoding="utf-8"))
    studio.evaluate("render", {"template": template, "names": store.list()})
    return studio
