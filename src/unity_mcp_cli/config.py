from __future__ import annotations

import json
import os
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from platformdirs import user_config_path

from .errors import ConfigError

PROJECT_CONFIG_NAME = ".unity-mcp-cli.json"


@dataclass(frozen=True)
class ServerConfig:
    executable: str = "mcp-for-unity"
    args: tuple[str, ...] = ("--transport", "stdio")
    env: dict[str, str] = field(default_factory=dict)
    cwd: Path | None = None
    python: str | None = None
    script: str | None = None

    def process(self) -> tuple[str, list[str]]:
        if self.script:
            return self.python or "python", [self.script, *self.args]
        return self.executable, list(self.args)


@dataclass(frozen=True)
class AppConfig:
    profile: str
    server: ServerConfig
    project: Path | None
    instance: str | None
    registry_dir: Path
    timeout: float


def user_config_file() -> Path:
    return user_config_path("unity-mcp-cli", appauthor=False) / "config.json"


def find_project_config(start: Path | None = None) -> Path | None:
    current = (start or Path.cwd()).resolve()
    for directory in (current, *current.parents):
        candidate = directory / PROJECT_CONFIG_NAME
        if candidate.is_file():
            return candidate
    return None


def load_config(
    *,
    profile: str | None = None,
    project: str | None = None,
    instance: str | None = None,
    timeout: float | None = None,
    cwd: Path | None = None,
) -> AppConfig:
    user_data = _read_config(user_config_file())
    project_file = find_project_config(cwd)
    project_data = _read_config(project_file) if project_file else {}
    profile_name = (
        profile
        or project_data.get("defaultProfile")
        or user_data.get("defaultProfile")
        or "default"
    )

    merged: dict[str, Any] = {
        "server": {"executable": "mcp-for-unity", "args": ["--transport", "stdio"]},
        "timeout": 30.0,
    }
    for source in (user_data, project_data):
        common = {
            key: value for key, value in source.items() if key not in ("profiles", "defaultProfile")
        }
        merged = _deep_merge(merged, common)
        selected = source.get("profiles", {}).get(profile_name, {})
        if not isinstance(selected, dict):
            raise ConfigError(f"Profile '{profile_name}' must be a JSON object")
        merged = _deep_merge(merged, selected)

    server_data = merged.get("server", {})
    if not isinstance(server_data, dict):
        raise ConfigError("The 'server' configuration must be a JSON object")
    args = server_data.get("args", ["--transport", "stdio"])
    env = server_data.get("env", {})
    if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
        raise ConfigError("server.args must be an array of strings")
    if not isinstance(env, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in env.items()
    ):
        raise ConfigError("server.env must be an object containing string values")

    configured_project = project if project is not None else merged.get("project")
    configured_instance = instance if instance is not None else merged.get("instance")
    registry_value = merged.get("registryDir") or os.environ.get("UNITY_MCP_STATUS_DIR")
    registry_dir = (
        Path(registry_value).expanduser() if registry_value else Path.home() / ".unity-mcp"
    )
    configured_timeout = timeout if timeout is not None else merged.get("timeout", 30.0)
    try:
        timeout_value = float(configured_timeout)
    except (TypeError, ValueError) as exc:
        raise ConfigError("timeout must be a number") from exc
    if timeout_value <= 0:
        raise ConfigError("timeout must be greater than zero")

    server = ServerConfig(
        executable=str(server_data.get("executable", "mcp-for-unity")),
        args=tuple(args),
        env=dict(env),
        cwd=_optional_path(server_data.get("cwd")),
        python=_optional_string(server_data.get("python")),
        script=_optional_string(server_data.get("script")),
    )
    return AppConfig(
        profile=profile_name,
        server=server,
        project=_optional_path(configured_project),
        instance=_optional_string(configured_instance),
        registry_dir=registry_dir.resolve(),
        timeout=timeout_value,
    )


def _read_config(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Cannot read configuration file '{path}': {exc}") from exc
    if not isinstance(value, dict):
        raise ConfigError(f"Configuration file '{path}' must contain a JSON object")
    return value


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def _optional_path(value: Any) -> Path | None:
    if value in (None, ""):
        return None
    if not isinstance(value, (str, os.PathLike)):
        raise ConfigError(f"Expected a path string, got {type(value).__name__}")
    return Path(value).expanduser().resolve()


def _optional_string(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ConfigError(f"Expected a string, got {type(value).__name__}")
    return value
