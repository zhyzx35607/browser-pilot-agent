"""Pure domain helpers for previewing parameterised browser recipes.

The functions in this module deliberately do not import Playwright or start a
browser.  A caller can collect the inputs, render the substituted steps, and
ask for confirmation before handing :attr:`RecipePreview.resolved_recipe` to
the runner.
"""

from __future__ import annotations

import copy
import json
import re
import shlex
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any


_PARAMETER = re.compile(r"\{\{param:([^\W\d][\w.-]*)\}\}")
_PARAMETER_NAME = re.compile(r"^[^\W\d][\w.-]*$")
_SENSITIVE_PARAMETER = re.compile(
    r"password|passwd|secret|token|api[_-]?key|access[_-]?key|auth|credential|cookie",
    re.IGNORECASE,
)
REDACTED_VALUE = "REPLACE_ME"


class RecipePreviewError(ValueError):
    """Raised when a recipe cannot be represented as a preview."""


class MissingRecipeParameter(RecipePreviewError):
    """Raised when execution is requested without all recipe parameters."""

    def __init__(self, names: Iterable[str], *, step: int | None = None) -> None:
        self.names = tuple(dict.fromkeys(names))
        self.step = step
        if step is None:
            detail = ", ".join(repr(name) for name in self.names)
            message = f"配方需要参数：{detail}"
        else:
            detail = ", ".join(repr(name) for name in self.names)
            message = f"第 {step} 步需要参数：{detail}"
        super().__init__(message)


class PreviewConfirmationRequired(RecipePreviewError):
    """Raised when a caller attempts execution without explicit confirmation."""

    def __init__(self) -> None:
        super().__init__("请先确认配方预览，再执行浏览器操作")


@dataclass(frozen=True)
class RecipeParameter:
    """A parameter requested by one or more ``{{param:name}}`` placeholders."""

    name: str
    occurrences: int = 1
    sensitive: bool = False


@dataclass(frozen=True)
class PreviewStep:
    """One substituted recipe step suitable for display to a user."""

    index: int
    action: str
    config: Mapping[str, Any]
    target: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "step": self.index,
            "action": self.action,
            "target": self.target,
            "config": copy.deepcopy(dict(self.config)),
        }


@dataclass(frozen=True)
class RecipePreview:
    """Resolved recipe data and its safe, display-oriented step preview.

    ``redacted_recipe`` and ``steps`` are safe to print.  The unredacted copy
    is kept separately and can only be obtained through
    :meth:`execution_recipe`, which requires an explicit confirmation flag.
    """

    recipe_name: str
    parameters: tuple[RecipeParameter, ...]
    provided: tuple[str, ...]
    missing: tuple[str, ...]
    steps: tuple[PreviewStep, ...]
    redacted_recipe: Mapping[str, Any] = field(repr=False)
    resolved_recipe: Mapping[str, Any] = field(repr=False)

    @property
    def ready(self) -> bool:
        """Whether all placeholders have values and execution may be prepared."""

        return not self.missing

    @property
    def browser_started(self) -> bool:
        """Preview is always offline.  This is useful for callers and tests."""

        return False

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable, redacted preview representation."""

        return {
            "recipe": self.recipe_name,
            "parameters": [
                {
                    "name": parameter.name,
                    "occurrences": parameter.occurrences,
                    "sensitive": parameter.sensitive,
                    "provided": parameter.name in self.provided,
                }
                for parameter in self.parameters
            ],
            "provided": list(self.provided),
            "missing": list(self.missing),
            "ready": self.ready,
            "browser_started": False,
            "steps": [step.as_dict() for step in self.steps],
        }

    def execution_recipe(self, *, confirmed: bool = False) -> dict[str, Any]:
        """Return the resolved recipe after an explicit confirmation.

        A missing parameter is reported before the confirmation gate so callers
        can ask for the missing input and render a fresh preview.  The returned
        mapping is a deep copy and can be passed to an executor safely.
        """

        if self.missing:
            raise MissingRecipeParameter(self.missing)
        if not confirmed:
            raise PreviewConfirmationRequired()
        return copy.deepcopy(dict(self.resolved_recipe))

    def render(self) -> str:
        """Render a concise Chinese preview without exposing sensitive values."""

        return render_recipe_preview(self)


def is_sensitive_parameter(name: str) -> bool:
    """Return whether a parameter name conventionally carries a secret."""

    return bool(_SENSITIVE_PARAMETER.search(name))


def collect_recipe_parameters(recipe: Mapping[str, Any]) -> tuple[RecipeParameter, ...]:
    """Collect placeholders in first-seen order, including nested configs."""

    counts: dict[str, int] = {}
    for value in _walk_values(recipe):
        if not isinstance(value, str):
            continue
        for match in _PARAMETER.finditer(value):
            name = match.group(1)
            counts[name] = counts.get(name, 0) + 1
    return tuple(
        RecipeParameter(
            name=name,
            occurrences=count,
            sensitive=is_sensitive_parameter(name),
        )
        for name, count in counts.items()
    )


def prepare_recipe_preview(
    recipe: Mapping[str, Any],
    params: Mapping[str, Any] | None = None,
    *,
    url: str | None = None,
    recipe_name: str | None = None,
) -> RecipePreview:
    """Resolve recipe inputs and create a browser-free substituted preview.

    Missing values are retained as placeholders in the display copy and are
    listed in :attr:`RecipePreview.missing`.  This allows a UI or CLI to show
    the complete input form before execution.  Values supplied for sensitive
    parameters are replaced with ``REPLACE_ME`` in the display copy while the
    private execution copy retains their actual values.
    """

    _validate_preview_shape(recipe)
    values = dict(params or {})
    for name in values:
        if not isinstance(name, str) or not _PARAMETER_NAME.fullmatch(name):
            raise RecipePreviewError(f"参数名称无效：{name!r}")

    parameters = collect_recipe_parameters(recipe)
    missing: list[str] = []
    resolved = _substitute_tree(
        recipe,
        values,
        missing,
        redact=False,
        step=None,
    )
    # ``url`` follows run_recipe's first-navigation override semantics.  The
    # supplied URL is not treated as a parameter and is only applied once.
    if url is not None:
        _apply_first_navigation_url(resolved, url)
    redacted = _substitute_tree(
        recipe,
        values,
        [],
        redact=True,
        step=None,
    )
    if url is not None:
        _apply_first_navigation_url(redacted, url)

    # A missing placeholder can occur in any tree location.  Keep only the
    # parameter names represented by this recipe, in declaration order.
    missing_names = tuple(
        parameter.name for parameter in parameters if parameter.name not in values
    )
    supplied_names = tuple(
        parameter.name for parameter in parameters if parameter.name in values
    )
    steps = tuple(
        _preview_step(index, step)
        for index, step in enumerate(redacted["steps"], start=1)
    )
    name = recipe_name or str(recipe.get("name") or "配方")
    return RecipePreview(
        recipe_name=name,
        parameters=parameters,
        provided=supplied_names,
        missing=missing_names,
        steps=steps,
        redacted_recipe=redacted,
        resolved_recipe=resolved,
    )


def preview_recipe(
    recipe: Mapping[str, Any],
    params: Mapping[str, Any] | None = None,
    *,
    url: str | None = None,
    recipe_name: str | None = None,
) -> RecipePreview:
    """Backward-compatible short alias for :func:`prepare_recipe_preview`."""

    return prepare_recipe_preview(recipe, params, url=url, recipe_name=recipe_name)


def substitute_recipe(
    recipe: Mapping[str, Any],
    params: Mapping[str, Any] | None = None,
    *,
    url: str | None = None,
) -> dict[str, Any]:
    """Resolve every placeholder, raising when any required input is absent."""

    preview = prepare_recipe_preview(recipe, params, url=url)
    if preview.missing:
        raise MissingRecipeParameter(preview.missing)
    return copy.deepcopy(dict(preview.resolved_recipe))


def parse_recipe_params(entries: Iterable[str]) -> dict[str, str]:
    """Parse repeated ``name=value`` command-line entries.

    Splitting occurs at the first equals sign so URLs, tokens, and other values
    containing ``=`` remain intact.  A blank value is valid, while a missing or
    blank name is rejected.
    """

    params: dict[str, str] = {}
    for entry in entries:
        name, separator, value = str(entry).partition("=")
        name = name.strip()
        if not separator or not name or not _PARAMETER_NAME.fullmatch(name):
            raise RecipePreviewError(f"参数格式须为 键=值：{entry}")
        params[name] = value
    return params


def redact_parameters(params: Mapping[str, Any]) -> dict[str, str]:
    """Return command/report-safe parameter values."""

    return {
        str(name): REDACTED_VALUE if is_sensitive_parameter(str(name)) else str(value)
        for name, value in params.items()
    }


def redact_command(command: str) -> tuple[str, bool]:
    """Redact sensitive ``--param`` values from a shell command.

    The return value contains the safe command and whether a value was hidden.
    Both ``--param name=value`` and ``--param=name=value`` forms are handled.
    """

    try:
        arguments = shlex.split(command)
    except ValueError:
        return command, False

    redacted = False
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--param" and index + 1 < len(arguments):
            replacement, changed = _redact_parameter_argument(arguments[index + 1])
            arguments[index + 1] = replacement
            redacted = redacted or changed
            index += 2
            continue
        if argument.startswith("--param="):
            payload = argument[len("--param=") :]
            replacement, changed = _redact_parameter_argument(payload)
            arguments[index] = "--param=" + replacement
            redacted = redacted or changed
        index += 1
    return shlex.join(arguments), redacted


def require_execution_confirmation(
    preview: RecipePreview,
    *,
    confirmed: bool,
) -> dict[str, Any]:
    """Return the execution copy only when a complete preview is confirmed."""

    return preview.execution_recipe(confirmed=confirmed)


def render_recipe_preview(preview: RecipePreview) -> str:
    """Render substituted steps and parameter status for a terminal or UI."""

    lines = [f"任务配方：{preview.recipe_name}", "", "参数："]
    if preview.parameters:
        for parameter in preview.parameters:
            status = "已填写" if parameter.name in preview.provided else "待填写"
            sensitive = "（敏感值已隐藏）" if parameter.sensitive else ""
            lines.append(
                f"- {parameter.name}：{status}{sensitive}，使用 {parameter.occurrences} 处"
            )
    else:
        lines.append("- 无需输入参数")
    lines.extend(["", "操作预览："])
    for step in preview.steps:
        payload = json.dumps(dict(step.config), ensure_ascii=False, sort_keys=True)
        lines.append(f"{step.index}. {step.action}（目标：{step.target}） {payload}")
    lines.extend(
        [
            "",
            "状态：" + ("可执行，需确认后执行" if preview.ready else "等待填写参数"),
        ]
    )
    return "\n".join(lines)


def _walk_values(value: Any) -> Iterable[Any]:
    if isinstance(value, Mapping):
        for item in value.values():
            yield from _walk_values(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _walk_values(item)
    else:
        yield value


def _substitute_tree(
    value: Any,
    params: Mapping[str, Any],
    missing: list[str],
    *,
    redact: bool,
    step: int | None,
) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _substitute_tree(item, params, missing, redact=redact, step=step)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _substitute_tree(item, params, missing, redact=redact, step=step)
            for item in value
        ]
    if isinstance(value, tuple):
        return tuple(
            _substitute_tree(item, params, missing, redact=redact, step=step)
            for item in value
        )
    if not isinstance(value, str):
        return copy.deepcopy(value)

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in params:
            if name not in missing:
                missing.append(name)
            return match.group(0)
        if redact and is_sensitive_parameter(name):
            return REDACTED_VALUE
        return str(params[name])

    return _PARAMETER.sub(replace, value)


def _apply_first_navigation_url(recipe: dict[str, Any], url: str) -> None:
    steps = recipe.get("steps")
    if not isinstance(steps, list):
        return
    for step in steps:
        if not isinstance(step, Mapping) or "navigate" not in step:
            continue
        config = step.get("navigate")
        if not isinstance(config, dict):
            return
        target = str(config.get("url") or "")
        if "{{url}}" in target:
            config["url"] = target.replace("{{url}}", url)
        else:
            config["url"] = url
        return


def _preview_step(index: int, step: Any) -> PreviewStep:
    if not isinstance(step, Mapping) or len(step) != 1:
        raise RecipePreviewError(f"第 {index} 步必须只包含一个操作")
    action, config = next(iter(step.items()))
    if not isinstance(config, Mapping):
        raise RecipePreviewError(f"第 {index} 步的操作配置必须是映射")
    action_name = str(action)
    config_copy = copy.deepcopy(dict(config))
    target = _step_target(action_name, config_copy)
    return PreviewStep(index, action_name, config_copy, target)


def _step_target(action: str, config: Mapping[str, Any]) -> str:
    if action == "navigate":
        return str(config.get("url") or "")
    if "selector" in config:
        return str(config.get("selector") or "")
    if action == "screenshot":
        return str(config.get("name") or "当前页面")
    return "当前页面"


def _redact_parameter_argument(argument: str) -> tuple[str, bool]:
    name, separator, _ = argument.partition("=")
    if separator and is_sensitive_parameter(name):
        return f"{name}={REDACTED_VALUE}", True
    return argument, False


def _validate_preview_shape(recipe: Mapping[str, Any]) -> None:
    if not isinstance(recipe, Mapping):
        raise RecipePreviewError("配方内容必须是映射")
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RecipePreviewError("配方必须包含非空步骤列表")
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, Mapping) or len(step) != 1:
            raise RecipePreviewError(f"第 {index} 步必须只包含一个操作")
        _, config = next(iter(step.items()))
        if not isinstance(config, Mapping):
            raise RecipePreviewError(f"第 {index} 步的操作配置必须是映射")

