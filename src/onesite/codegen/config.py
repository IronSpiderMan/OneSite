import keyword
import re
import sys
import uuid
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlparse

from pydantic import TypeAdapter, ValidationError

from onesite.config import CustomFeature, LicenseConfig


class SiteConfigError(ValueError):
    """Raised when a project configuration cannot be loaded or validated."""


def validate_schedule_config(config: Dict[str, Any]) -> None:
    """Validate the optional calendar schedule declaration."""
    schedule = config.setdefault("schedule", {"enabled": False})
    if schedule is None:
        schedule = {"enabled": False}
        config["schedule"] = schedule
    if not isinstance(schedule, dict):
        raise SiteConfigError("site_config field 'schedule' must be an object.")
    unknown = set(schedule) - {"enabled", "target_model", "display_field"}
    if unknown:
        raise SiteConfigError("Unsupported schedule keys: " + ", ".join(sorted(unknown)))
    enabled = schedule.setdefault("enabled", False)
    if not isinstance(enabled, bool):
        raise SiteConfigError("schedule.enabled must be a boolean.")
    for key in ("target_model", "display_field"):
        value = schedule.get(key)
        if value is not None and (not isinstance(value, str) or not _MODULE_NAME_RE.fullmatch(value)):
            raise SiteConfigError(f"schedule.{key} must be a Python identifier.")
        if enabled and not value:
            raise SiteConfigError(f"schedule.{key} is required when schedule is enabled.")


_TOOL_INPUT_TYPE_ALIASES = {
    "str": "str",
    "string": "str",
    "text": "text",
    "number": "number",
    "bool": "bool",
    "boolean": "bool",
    "select": "select",
    "multi_select": "multi_select",
    "list": "multi_select",
    "date": "date",
    "datetime": "datetime",
    "file": "file",
    "files": "files",
    "json": "json",
}
_SCHEDULED_PARAM_TYPE_ALIASES = {
    "str": "str",
    "string": "str",
    "text": "str",
    "select": "str",
    "number": "number",
    "bool": "bool",
    "boolean": "bool",
    "multi_select": "multi_select",
    "list": "multi_select",
    "json": "json",
}
_TOOL_ROLES = {"user", "admin", "developer"}
_NAVIGATION_TYPES = {"model", "route", "group", "builtin"}
_NAVIGATION_BUILTINS = {
    "dashboard",
    "reports",
    "external-resources",
    "task-center",
    "tools",
    "scheduled-tasks",
}
_NAVIGATION_KEY_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_MODULE_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FRONTEND_ROUTE_ID_RE = re.compile(r"[a-z][a-z0-9_.-]*")
_TASK_CENTER_KINDS = {"import", "export", "tool", "scheduled_task"}


def validate_public_dashboard_config(config: Dict[str, Any]) -> None:
    """Validate the opt-in, read-only dashboard sharing configuration."""
    dashboard = config.setdefault("public_dashboard", {"enabled": False})
    if not isinstance(dashboard, dict):
        raise SiteConfigError("site_config.json field 'public_dashboard' must be an object.")
    unknown = set(dashboard) - {"enabled", "path", "title", "visualizations", "component"}
    if unknown:
        raise SiteConfigError(
            "site_config.json field 'public_dashboard' contains unsupported keys: "
            + ", ".join(sorted(unknown)) + "."
        )
    enabled = dashboard.setdefault("enabled", False)
    if not isinstance(enabled, bool):
        raise SiteConfigError("site_config.json field 'public_dashboard.enabled' must be a boolean.")
    path = dashboard.setdefault("path", "/share/dashboard")
    if not isinstance(path, str) or not path.startswith("/") or path == "/" or "?" in path or "#" in path:
        raise SiteConfigError("site_config.json field 'public_dashboard.path' must be a non-root absolute route path.")
    title = dashboard.setdefault("title", "Dashboard")
    if not isinstance(title, str) or not title.strip():
        raise SiteConfigError("site_config.json field 'public_dashboard.title' must be a non-empty string.")
    visualizations = dashboard.setdefault("visualizations", [])
    if not isinstance(visualizations, list) or any(not isinstance(key, str) or not key for key in visualizations):
        raise SiteConfigError("site_config.json field 'public_dashboard.visualizations' must be an array of visualization keys.")
    if len(set(visualizations)) != len(visualizations):
        raise SiteConfigError("site_config.json field 'public_dashboard.visualizations' must not contain duplicate keys.")
    if enabled and not visualizations:
        raise SiteConfigError("An enabled public_dashboard must list at least one visualization.")
    component = dashboard.setdefault("component", None)
    if component is not None and (
        not isinstance(component, str) or component.startswith("/") or ".." in component
    ):
        raise SiteConfigError("site_config.json field 'public_dashboard.component' must be a relative frontend feature path.")


def validate_custom_features_config(config: Dict[str, Any]) -> None:
    """Validate and normalize SiteConfig-owned custom feature declarations."""
    raw_features = config.setdefault("custom_features", [])
    if not isinstance(raw_features, list):
        raise SiteConfigError(
            "site_config field 'custom_features' must be an array."
        )
    try:
        features = TypeAdapter(list[CustomFeature]).validate_python(raw_features)
    except ValidationError as exc:
        raise SiteConfigError(f"Invalid custom_features configuration: {exc}") from exc

    seen: set[str] = set()
    for feature in features:
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]*", feature.name)
            or keyword.iskeyword(feature.name)
        ):
            raise SiteConfigError(
                f"Custom feature name {feature.name!r} must use lowercase snake_case "
                "and be a valid Python module name."
            )
        if feature.name in seen:
            raise SiteConfigError(
                f"Custom feature name {feature.name!r} is declared more than once."
            )
        seen.add(feature.name)
    config["custom_features"] = [
        feature.model_dump(mode="json", exclude_none=True) for feature in features
    ]


def validate_task_center_config(config: Dict[str, Any]) -> None:
    """Validate task kind/name pairs hidden from the unified Task Center."""
    task_center = config.setdefault("task_center", {"hidden": []})
    if not isinstance(task_center, dict):
        raise SiteConfigError(
            "site_config.json field 'task_center' must be a JSON object."
        )
    unknown = set(task_center) - {"hidden"}
    if unknown:
        raise SiteConfigError(
            "site_config.json field 'task_center' contains unsupported keys: "
            f"{', '.join(sorted(unknown))}."
        )
    hidden = task_center.setdefault("hidden", [])
    if not isinstance(hidden, list):
        raise SiteConfigError(
            "site_config.json field 'task_center.hidden' must be a JSON array."
        )

    seen: set[tuple[str, str]] = set()
    for index, item in enumerate(hidden):
        field = f"site_config.json field 'task_center.hidden[{index}]'"
        if not isinstance(item, dict):
            raise SiteConfigError(f"{field} must be a JSON object.")
        unknown = set(item) - {"kind", "name"}
        if unknown:
            raise SiteConfigError(
                f"{field} contains unsupported keys: {', '.join(sorted(unknown))}."
            )
        kind = item.get("kind")
        if kind not in _TASK_CENTER_KINDS:
            raise SiteConfigError(
                f"{field}.kind must be import, export, tool, or scheduled_task."
            )
        name = item.get("name")
        if not isinstance(name, str) or not _MODULE_NAME_RE.fullmatch(name):
            raise SiteConfigError(
                f"{field}.name must be a valid task or model module name."
            )
        key = (kind, name)
        if key in seen:
            raise SiteConfigError(f"{field} duplicates hidden task {kind}:{name}.")
        seen.add(key)


def validate_external_resource_providers_config(config: Dict[str, Any]) -> None:
    """Normalize configured provider names to import-safe source modules."""
    providers = config.setdefault("providers", {})
    if not isinstance(providers, dict):
        raise SiteConfigError("site_config.json field 'providers' must be an object.")

    normalized: dict[str, dict[str, str]] = {}
    modules: set[str] = set()
    for name, definition in providers.items():
        field = f"site_config.json field 'providers.{name}'"
        if not isinstance(name, str) or not name:
            raise SiteConfigError("site_config.json field 'providers' keys must be non-empty strings.")
        if definition is None:
            definition = {}
        if not isinstance(definition, dict):
            raise SiteConfigError(f"{field} must be an object.")
        unknown = set(definition) - {"module"}
        if unknown:
            raise SiteConfigError(
                f"{field} contains unsupported keys: {', '.join(sorted(unknown))}."
            )
        module = definition.get("module", name)
        if not isinstance(module, str) or not _MODULE_NAME_RE.fullmatch(module):
            raise SiteConfigError(
                f"{field}.module must be a valid Python module identifier."
            )
        if module in modules:
            raise SiteConfigError(
                f"{field}.module duplicates the configured provider module {module!r}."
            )
        modules.add(module)
        normalized[name] = {"module": module}
    config["providers"] = normalized


def _default_desktop_identifier(project_name: str) -> str:
    """Build a stable reverse-domain identifier from a project name."""
    slug = re.sub(r"[^A-Za-z0-9-]+", "-", project_name).strip("-").lower()
    if not slug:
        slug = "app"
    if slug[0].isdigit():
        slug = f"app-{slug}"
    return f"com.onesite.{slug}"


def validate_desktop_config(config: Dict[str, Any]) -> None:
    """Validate and fill defaults for the generated Tauri desktop shell."""
    desktop = config.setdefault("desktop", {})
    if not isinstance(desktop, dict):
        raise SiteConfigError("site_config.json field 'desktop' must be a JSON object.")

    project_name = str(config.get("project_name", "OneSite"))
    identifier = desktop.setdefault(
        "identifier", _default_desktop_identifier(project_name)
    )
    if (
        not isinstance(identifier, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", identifier)
        or "." not in identifier
    ):
        raise SiteConfigError(
            "site_config.json field 'desktop.identifier' must be a reverse-domain "
            "identifier containing only letters, digits, periods, and hyphens."
        )

    version = desktop.setdefault("version", "0.1.0")
    if not isinstance(version, str) or not re.fullmatch(
        r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", version
    ):
        raise SiteConfigError(
            "site_config.json field 'desktop.version' must be a semantic version, "
            "for example '1.0.0'."
        )

    default_api_url = config.get("api_url", "")
    if not isinstance(default_api_url, str) or not default_api_url.startswith(
        ("http://", "https://")
    ):
        default_api_url = "http://127.0.0.1:8000/api/v1"
    api_url = desktop.setdefault("api_url", default_api_url)
    parsed_api_url = urlparse(api_url) if isinstance(api_url, str) else None
    if (
        parsed_api_url is None
        or parsed_api_url.scheme not in {"http", "https"}
        or not parsed_api_url.netloc
    ):
        raise SiteConfigError(
            "site_config.json field 'desktop.api_url' must be an absolute http(s) URL."
        )

    for key, default in (("width", 1280), ("height", 800)):
        value = desktop.setdefault(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or value < 400:
            raise SiteConfigError(
                f"site_config.json field 'desktop.{key}' must be an integer of at least 400."
            )


def validate_navigation_config(config: Dict[str, Any]) -> None:
    """Validate the declarative frontend navigation tree.

    Model references are checked later, after model introspection.  Keeping the
    structural validation here makes malformed ``site_config.json`` fail before
    it can write generated files or environment configuration.
    """
    navigation = config.get("navigation")
    if navigation is None:
        return
    if not isinstance(navigation, list):
        raise SiteConfigError("site_config.json field 'navigation' must be an array.")

    seen_models: set[str] = set()
    seen_routes: set[str] = set()
    seen_groups: set[str] = set()
    seen_builtins: set[str] = set()

    def fail(path: str, message: str) -> None:
        raise SiteConfigError(f"site_config.json field '{path}' {message}.")

    def validate_visible(value: Any, path: str) -> None:
        if value is None:
            return
        if isinstance(value, list) and all(role in _TOOL_ROLES for role in value):
            return
        if isinstance(value, dict) and all(
            role in _TOOL_ROLES and isinstance(allowed, bool)
            for role, allowed in value.items()
        ):
            return
        fail(path, "must be a role list or a role-to-boolean object")

    def validate_node(node: Any, path: str, *, in_group: bool = False) -> None:
        if not isinstance(node, dict):
            fail(path, "must be an object")
        node_type = node.get("type")
        if node_type not in _NAVIGATION_TYPES:
            fail(path + ".type", "must be model, route, group, or builtin")

        if node_type == "model":
            model = node.get("model")
            if not isinstance(model, str) or not _MODULE_NAME_RE.fullmatch(model):
                fail(path + ".model", "must be a non-empty model module name")
            if model in seen_models:
                fail(path + ".model", f"references duplicate model '{model}'")
            seen_models.add(model)
            return

        if node_type == "route":
            route = node.get("route")
            if not isinstance(route, str) or not _FRONTEND_ROUTE_ID_RE.fullmatch(route):
                fail(path + ".route", "must be a frontend feature route ID")
            if route in seen_routes:
                fail(path + ".route", f"references duplicate route '{route}'")
            seen_routes.add(route)
            return

        if node_type == "builtin":
            key = node.get("key")
            if key not in _NAVIGATION_BUILTINS:
                fail(
                    path + ".key",
                    "must be dashboard, reports, external-resources, tools, "
                    "scheduled-tasks, or task-center",
                )
            if key in seen_builtins:
                fail(path + ".key", f"references duplicate builtin '{key}'")
            seen_builtins.add(key)
            return

        if in_group:
            fail(path, "cannot contain nested groups; only two menu levels are supported")
        key = node.get("key")
        if not isinstance(key, str) or not _NAVIGATION_KEY_RE.fullmatch(key):
            fail(path + ".key", "must be a non-empty group key")
        if key in seen_groups:
            fail(path + ".key", f"references duplicate group '{key}'")
        seen_groups.add(key)
        label = node.get("label")
        if (
            not isinstance(label, dict)
            or not all(isinstance(label.get(language), str) and label[language] for language in ("zh", "en"))
        ):
            fail(path + ".label", "must provide non-empty zh and en labels")
        icon = node.get("icon", "Folder")
        if not isinstance(icon, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", icon):
            fail(path + ".icon", "must be a valid Lucide component name")
        if "default_open" in node and not isinstance(node["default_open"], bool):
            fail(path + ".default_open", "must be a boolean")
        validate_visible(node.get("visible"), path + ".visible")
        children = node.get("children")
        if not isinstance(children, list) or not children:
            fail(path + ".children", "must be a non-empty array")
        for index, child in enumerate(children):
            validate_node(child, f"{path}.children[{index}]", in_group=True)

    for index, node in enumerate(navigation):
        validate_node(node, f"navigation[{index}]")

def validate_tools_config(config: Dict[str, Any]) -> None:
    """Validate and normalize project tool definitions."""
    tools = config.get("tools")
    if tools is None:
        return
    if not isinstance(tools, list):
        raise SiteConfigError("site_config.json field 'tools' must be a JSON array.")

    seen_tools: set[str] = set()
    seen_handlers: set[str] = set()
    for index, tool in enumerate(tools):
        field = f"site_config.json field 'tools[{index}]'"
        if not isinstance(tool, dict):
            raise SiteConfigError(f"{field} must be a JSON object.")

        name = tool.get("name")
        if (
            not isinstance(name, str)
            or not name.isidentifier()
            or keyword.iskeyword(name)
            or name == "__init__"
        ):
            raise SiteConfigError(f"{field}.name must be a valid Python identifier.")
        if name in seen_tools:
            raise SiteConfigError(f"{field}.name duplicates tool {name!r}.")
        seen_tools.add(name)

        handler = tool.setdefault("handler", name)
        if (
            not isinstance(handler, str)
            or not handler.isidentifier()
            or keyword.iskeyword(handler)
            or handler == "__init__"
        ):
            raise SiteConfigError(f"{field}.handler must be a valid Python identifier.")
        if not tool.get("class_path"):
            if handler in seen_handlers:
                raise SiteConfigError(f"{field}.handler duplicates handler {handler!r}.")
            seen_handlers.add(handler)

        title = tool.setdefault("title", name.replace("_", " ").title())
        if not isinstance(title, str) or not title.strip():
            raise SiteConfigError(f"{field}.title must be a non-empty string.")
        tool.setdefault("description", "")

        permissions = tool.setdefault("permissions", ["admin", "developer"])
        if (
            not isinstance(permissions, list)
            or not permissions
            or any(role not in _TOOL_ROLES for role in permissions)
        ):
            raise SiteConfigError(
                f"{field}.permissions must be a non-empty array containing "
                "user, admin, or developer."
            )

        execution = tool.setdefault("execution", {"mode": "background"})
        if not isinstance(execution, dict):
            raise SiteConfigError(f"{field}.execution must be a JSON object.")
        if execution.setdefault("mode", "background") != "background":
            raise SiteConfigError(f"{field}.execution.mode currently only supports 'background'.")
        timeout = execution.setdefault("timeout_seconds", 600)
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
            raise SiteConfigError(f"{field}.execution.timeout_seconds must be a positive integer.")

        inputs = tool.setdefault("inputs", [])
        if not isinstance(inputs, list):
            raise SiteConfigError(f"{field}.inputs must be a JSON array.")
        seen_inputs: set[str] = set()
        for input_index, input_config in enumerate(inputs):
            input_field = f"{field}.inputs[{input_index}]"
            if not isinstance(input_config, dict):
                raise SiteConfigError(f"{input_field} must be a JSON object.")
            input_name = input_config.get("name")
            if not tool.get("class_path") and (
                not isinstance(input_name, str)
                or not input_name.isidentifier()
                or keyword.iskeyword(input_name)
                or input_name == "context"
            ):
                raise SiteConfigError(f"{input_field}.name must be a valid Python identifier.")
            if input_name in seen_inputs:
                raise SiteConfigError(f"{input_field}.name duplicates input {input_name!r}.")
            seen_inputs.add(input_name)

            configured_input_type = input_config.get("type")
            input_type = (
                _TOOL_INPUT_TYPE_ALIASES.get(configured_input_type)
                if isinstance(configured_input_type, str)
                else None
            )
            if input_type is None:
                supported = ", ".join(sorted(_TOOL_INPUT_TYPE_ALIASES))
                raise SiteConfigError(f"{input_field}.type must be one of: {supported}.")
            input_config["type"] = input_type
            input_config.setdefault("label", input_name.replace("_", " ").title())
            input_config.setdefault("required", False)
            if not isinstance(input_config["required"], bool):
                raise SiteConfigError(f"{input_field}.required must be a boolean.")

            if input_type == "number":
                number_kind = input_config.setdefault("number_kind", "float")
                if number_kind not in {"int", "float"}:
                    raise SiteConfigError(f"{input_field}.number_kind must be 'int' or 'float'.")
            if input_type in {"select", "multi_select"}:
                options = input_config.get("options")
                if not isinstance(options, list) or not options:
                    raise SiteConfigError(f"{input_field}.options must be a non-empty array.")
                if any(
                    isinstance(option, dict) and "value" not in option
                    for option in options
                ):
                    raise SiteConfigError(
                        f"{input_field}.options objects must contain a value."
                    )
            if input_type in {"file", "files"}:
                max_size = input_config.setdefault("max_size_mb", 20)
                if isinstance(max_size, bool) or not isinstance(max_size, (int, float)) or max_size <= 0:
                    raise SiteConfigError(f"{input_field}.max_size_mb must be a positive number.")
            if input_type == "files":
                max_files = input_config.setdefault("max_files", 10)
                if isinstance(max_files, bool) or not isinstance(max_files, int) or max_files <= 0:
                    raise SiteConfigError(f"{input_field}.max_files must be a positive integer.")

        result = tool.setdefault("result", {"type": "json"})
        if not isinstance(result, dict) or result.setdefault("type", "json") not in {
            "json", "text", "file", "toast"
        }:
            raise SiteConfigError(
                f"{field}.result.type must be json, text, file, or toast."
            )


def validate_scheduled_tasks_config(config: Dict[str, Any]) -> None:
    """Validate scheduled tasks and normalize legacy schedule/param shapes."""
    tasks = config.get("scheduled_tasks")
    if tasks is None:
        return
    if not isinstance(tasks, list):
        raise SiteConfigError(
            "site_config.json field 'scheduled_tasks' must be a JSON array."
        )

    seen_names: set[str] = set()
    seen_handlers: set[str] = set()
    for index, task in enumerate(tasks):
        field = f"site_config.json field 'scheduled_tasks[{index}]'"
        if not isinstance(task, dict):
            raise SiteConfigError(f"{field} must be a JSON object.")
        name = task.get("name")
        if (
            not isinstance(name, str)
            or not name.isidentifier()
            or keyword.iskeyword(name)
            or name == "__init__"
        ):
            raise SiteConfigError(f"{field}.name must be a valid Python identifier.")
        if name in seen_names:
            raise SiteConfigError(f"{field}.name duplicates task {name!r}.")
        seen_names.add(name)

        handler = task.setdefault("handler", name)
        if (
            not isinstance(handler, str)
            or not handler.isidentifier()
            or keyword.iskeyword(handler)
            or handler == "__init__"
        ):
            raise SiteConfigError(f"{field}.handler must be a valid Python identifier.")
        if not task.get("class_path"):
            if handler in seen_handlers:
                raise SiteConfigError(f"{field}.handler duplicates handler {handler!r}.")
            seen_handlers.add(handler)

        task.setdefault("title", name.replace("_", " ").title())
        task.setdefault("description", "")
        task.setdefault("enabled", True)
        if not isinstance(task["enabled"], bool):
            raise SiteConfigError(f"{field}.enabled must be a boolean.")

        schedule = task.get("schedule")
        if schedule is not None:
            if not isinstance(schedule, dict):
                raise SiteConfigError(f"{field}.schedule must be a JSON object.")
            schedule_type = schedule.get("type")
            if schedule_type == "cron":
                cron = schedule.get("cron")
                if not isinstance(cron, str) or len(cron.split()) != 5:
                    raise SiteConfigError(
                        f"{field}.schedule.cron must be a five-part cron expression."
                    )
                task["cron"] = cron
                task["interval"] = 0
            elif schedule_type == "interval":
                seconds = schedule.get("seconds")
                if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds <= 0:
                    raise SiteConfigError(
                        f"{field}.schedule.seconds must be a positive integer."
                    )
                task["cron"] = ""
                task["interval"] = seconds
            else:
                raise SiteConfigError(
                    f"{field}.schedule.type must be 'cron' or 'interval'."
                )
        else:
            interval = task.setdefault("interval", 0)
            if isinstance(interval, bool) or not isinstance(interval, int) or interval < 0:
                raise SiteConfigError(f"{field}.interval must be a non-negative integer.")
            cron = task.setdefault("cron", "")
            if interval == 0 and (not isinstance(cron, str) or len(cron.split()) != 5):
                raise SiteConfigError(
                    f"{field}.cron must be a five-part cron expression when interval is 0."
                )
            task["schedule"] = (
                {"type": "interval", "seconds": interval}
                if interval > 0
                else {"type": "cron", "cron": cron}
            )

        timeout = task.setdefault("timeout_seconds", 600)
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
            raise SiteConfigError(f"{field}.timeout_seconds must be a positive integer.")
        if task.setdefault("overlap", "skip") not in {"skip", "queue"}:
            raise SiteConfigError(f"{field}.overlap must be 'skip' or 'queue'.")
        permissions = task.setdefault("manual_permissions", ["admin", "developer"])
        if (
            not isinstance(permissions, list)
            or not permissions
            or any(role not in _TOOL_ROLES for role in permissions)
        ):
            raise SiteConfigError(
                f"{field}.manual_permissions must contain user, admin, or developer."
            )
        notify = task.setdefault(
            "notify",
            {"on_success": False, "on_failure": True, "roles": ["developer"]},
        )
        if not isinstance(notify, dict):
            raise SiteConfigError(f"{field}.notify must be a JSON object.")
        notify.setdefault("on_success", False)
        notify.setdefault("on_failure", True)
        notify.setdefault("roles", ["developer"])
        if not isinstance(notify["on_success"], bool) or not isinstance(
            notify["on_failure"], bool
        ):
            raise SiteConfigError(
                f"{field}.notify success/failure settings must be booleans."
            )
        if not isinstance(notify["roles"], list) or any(
            role not in _TOOL_ROLES for role in notify["roles"]
        ):
            raise SiteConfigError(f"{field}.notify.roles contains an unknown role.")

        raw_params = task.setdefault("params", {})
        if isinstance(raw_params, list):
            normalized_params: dict[str, dict] = {}
            for param_index, param in enumerate(raw_params):
                param_field = f"{field}.params[{param_index}]"
                if not isinstance(param, dict):
                    raise SiteConfigError(f"{param_field} must be a JSON object.")
                param_name = param.get("name")
                if (
                    not isinstance(param_name, str)
                    or not param_name.isidentifier()
                    or keyword.iskeyword(param_name)
                    or param_name == "context"
                ):
                    raise SiteConfigError(f"{param_field}.name must be a valid Python identifier.")
                if param_name in normalized_params:
                    raise SiteConfigError(
                        f"{param_field}.name duplicates parameter {param_name!r}."
                    )
                configured_param_type = param.get("type")
                param_type = (
                    _SCHEDULED_PARAM_TYPE_ALIASES.get(configured_param_type)
                    if isinstance(configured_param_type, str)
                    else None
                )
                if param_type is None:
                    raise SiteConfigError(
                        f"{param_field}.type is not supported for scheduled tasks."
                    )
                default = param.get("default")
                normalized_params[param_name] = {
                    "type": param_type,
                    "default": default,
                    "value": default,
                    "label": param.get("label", param_name.replace("_", " ").title()),
                }
            task["params"] = raw_params = normalized_params
        if not isinstance(raw_params, dict):
            raise SiteConfigError(f"{field}.params must be an object or array.")
        for param_name, param in raw_params.items():
            param_field = f"{field}.params.{param_name}"
            if (
                not isinstance(param_name, str)
                or not param_name.isidentifier()
                or keyword.iskeyword(param_name)
                or param_name == "context"
            ):
                raise SiteConfigError(f"{param_field} must use a valid Python identifier.")
            configured_param_type = param.get("type") if isinstance(param, dict) else None
            param_type = (
                _SCHEDULED_PARAM_TYPE_ALIASES.get(configured_param_type)
                if isinstance(configured_param_type, str)
                else None
            )
            if param_type is None:
                raise SiteConfigError(
                    f"{param_field}.type must be str/string, number, bool/boolean, "
                    "multi_select/list, or json."
                )
            param["type"] = param_type
            param.setdefault("default", None)
            param.setdefault("value", param["default"])
            param.setdefault("label", param_name.replace("_", " ").title())


def validate_mqtt_config(config: Dict[str, Any]) -> None:
    """Validate and normalize the MQTT section used by code generation."""
    mqtt = config.get("mqtt")
    if mqtt is None:
        return
    if not isinstance(mqtt, dict):
        raise SiteConfigError("site_config.json field 'mqtt' must be a JSON object.")

    callbacks = mqtt.get("callbacks", [])
    if not isinstance(callbacks, list):
        raise SiteConfigError(
            "site_config.json field 'mqtt.callbacks' must be a JSON array."
        )

    seen: set[tuple[str, str]] = set()
    for index, callback in enumerate(callbacks):
        field = f"site_config.json field 'mqtt.callbacks[{index}]'"
        if not isinstance(callback, dict):
            raise SiteConfigError(f"{field} must be a JSON object.")

        topic = callback.get("topic")
        if not isinstance(topic, str) or not topic.strip():
            raise SiteConfigError(f"{field}.topic must be a non-empty string.")

        handler = callback.get("handler")
        if (
            not isinstance(handler, str)
            or not handler.isidentifier()
            or keyword.iskeyword(handler)
            or handler == "__init__"
        ):
            raise SiteConfigError(
                f"{field}.handler must be a valid Python identifier."
            )

        qos = callback.setdefault("qos", 1)
        if isinstance(qos, bool) or qos not in (0, 1, 2):
            raise SiteConfigError(f"{field}.qos must be 0, 1, or 2.")

        registration = (topic, handler)
        if registration in seen:
            raise SiteConfigError(
                f"{field} duplicates MQTT callback {topic!r} -> {handler!r}."
            )
        seen.add(registration)


def validate_kafka_config(config: Dict[str, Any]) -> None:
    """Validate and normalize the Kafka section used by code generation."""
    kafka = config.get("kafka")
    if kafka is None:
        return
    if not isinstance(kafka, dict):
        raise SiteConfigError("site_config.json field 'kafka' must be a JSON object.")

    brokers = kafka.get("brokers")
    if (
        not isinstance(brokers, list)
        or not brokers
        or any(not isinstance(broker, str) or not broker.strip() for broker in brokers)
    ):
        raise SiteConfigError(
            "site_config.json field 'kafka.brokers' must be a non-empty JSON array of strings."
        )

    callbacks = kafka.get("callbacks", [])
    if not isinstance(callbacks, list):
        raise SiteConfigError(
            "site_config.json field 'kafka.callbacks' must be a JSON array."
        )

    seen: set[tuple[str, str, str]] = set()
    for index, callback in enumerate(callbacks):
        field = f"site_config.json field 'kafka.callbacks[{index}]'"
        if not isinstance(callback, dict):
            raise SiteConfigError(f"{field} must be a JSON object.")

        topic = callback.get("topic")
        if not isinstance(topic, str) or not topic.strip():
            raise SiteConfigError(f"{field}.topic must be a non-empty string.")

        handler = callback.get("handler")
        if (
            not isinstance(handler, str)
            or not handler.isidentifier()
            or keyword.iskeyword(handler)
            or handler == "__init__"
        ):
            raise SiteConfigError(
                f"{field}.handler must be a valid Python identifier."
            )

        group_id = callback.setdefault("group_id", "onesite_backend")
        if not isinstance(group_id, str) or not group_id.strip():
            raise SiteConfigError(f"{field}.group_id must be a non-empty string.")

        registration = (topic, group_id, handler)
        if registration in seen:
            raise SiteConfigError(
                f"{field} duplicates Kafka callback {topic!r} -> {handler!r} "
                f"for group {group_id!r}."
            )
        seen.add(registration)


def validate_video_stream_config(config: Dict[str, Any]) -> None:
    """Validate optional external RTSP media-gateway settings."""
    video_stream = config.setdefault("video_stream", {})
    if not isinstance(video_stream, dict):
        raise SiteConfigError(
            "site_config.json field 'video_stream' must be a JSON object."
        )
    rtsp = video_stream.setdefault("rtsp", {})
    if not isinstance(rtsp, dict):
        raise SiteConfigError(
            "site_config.json field 'video_stream.rtsp' must be a JSON object."
        )
    enabled = rtsp.setdefault("enabled", False)
    if not isinstance(enabled, bool):
        raise SiteConfigError(
            "site_config.json field 'video_stream.rtsp.enabled' must be a boolean."
        )
    allowed_hosts = rtsp.setdefault("allowed_hosts", [])
    if not isinstance(allowed_hosts, list) or any(
        not isinstance(host, str) or not host.strip() for host in allowed_hosts
    ):
        raise SiteConfigError(
            "site_config.json field 'video_stream.rtsp.allowed_hosts' must be an array of non-empty strings."
        )
    if enabled and not allowed_hosts:
        raise SiteConfigError(
            "site_config.json field 'video_stream.rtsp.allowed_hosts' must contain at least one host or CIDR when RTSP preview is enabled."
        )
    timeout = rtsp.setdefault("connect_timeout_seconds", 10)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise SiteConfigError(
            "site_config.json field 'video_stream.rtsp.connect_timeout_seconds' must be a positive number."
        )
    rtsp.setdefault("media_api_url", "http://127.0.0.1:9997")
    rtsp.setdefault("hls_public_prefix", "/media-hls")


def load_site_config(cwd: Path) -> Dict[str, Any]:
    """Load the project configuration without silently discarding bad input.

    A malformed configuration used to be treated as an empty one.  The next
    sync then wrote default values into ``.env`` and generated a project with
    the wrong settings, which is much harder to recover from than a clear
    error at the configuration boundary.
    """
    python_config_path = cwd / "site_config.py"
    json_config_path = cwd / "site_config.json"
    likely_misnamed_python_config = cwd / "site_sync.py"
    if python_config_path.exists() and json_config_path.exists():
        raise SiteConfigError(
            f"Both {python_config_path.name} and {json_config_path.name} exist. "
            "Keep only one project configuration file."
        )
    if python_config_path.exists():
        return _load_python_site_config(python_config_path)
    if json_config_path.exists():
        import json

        try:
            config = json.loads(json_config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SiteConfigError(
                f"Unable to parse {json_config_path}: {exc}"
            ) from exc
        if not isinstance(config, dict):
            raise SiteConfigError(
                f"{json_config_path} must contain a JSON object at its top level."
            )
        if config.get("license") is not None:
            try:
                license_config = LicenseConfig.model_validate(config["license"])
            except ValidationError as exc:
                raise SiteConfigError(
                    f"Invalid license configuration in {json_config_path.name}: {exc}"
                ) from exc
            config["license"] = license_config.model_dump(exclude_none=True)
        return config
    if likely_misnamed_python_config.exists():
        raise SiteConfigError(
            f"Found {likely_misnamed_python_config.name}, but the project configuration "
            f"file must be named {python_config_path.name}. Rename the file and run "
            "`site sync` again."
        )
    return {}


def _load_python_site_config(config_path: Path) -> Dict[str, Any]:
    """Execute a trusted ``site_config.py`` and return its normalized data."""
    from onesite.config import SiteConfig
    from .model_imports import isolated_project_imports

    module_name = f"_onesite_project_config_{uuid.uuid4().hex}"
    spec = spec_from_file_location(module_name, config_path)
    if spec is None or spec.loader is None:
        raise SiteConfigError(f"Unable to load Python configuration from {config_path}.")
    module = module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        with isolated_project_imports(config_path.parent):
            spec.loader.exec_module(module)
            config = getattr(module, "config", None)
            if not isinstance(config, SiteConfig):
                raise SiteConfigError(
                    f"{config_path} must export `config = SiteConfig(...)`; "
                    f"got {type(config).__name__}."
                )
            return config.model_dump(mode="json", exclude_none=True)
    except SiteConfigError:
        raise
    except Exception as exc:
        raise SiteConfigError(
            f"Unable to load {config_path}: {exc.__class__.__name__}: {exc}"
        ) from exc
    finally:
        sys.modules.pop(module_name, None)
