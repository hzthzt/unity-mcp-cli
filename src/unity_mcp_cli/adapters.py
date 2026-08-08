from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .errors import ConfigError

Transform = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class Adapter:
    id: str
    description: str
    tool: str
    side_effects: str
    requires_editor: bool
    arguments: dict[str, Any]
    examples: tuple[str, ...]
    transform: Transform

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "sideEffects": self.side_effects,
            "requiresEditor": self.requires_editor,
            "arguments": self.arguments,
            "output": {"type": "object"},
            "examples": list(self.examples),
            "source": {"kind": "adapter", "tool": self.tool},
        }


def _fixed(**values: Any) -> Transform:
    def transform(arguments: dict[str, Any]) -> dict[str, Any]:
        return {**values, **arguments}

    return transform


def _required(
    *names: str, fixed: dict[str, Any] | None = None, rename: dict[str, str] | None = None
) -> Transform:
    def transform(arguments: dict[str, Any]) -> dict[str, Any]:
        missing = [name for name in names if arguments.get(name) in (None, "")]
        if missing:
            raise ConfigError(f"Missing required argument(s): {', '.join(missing)}")
        result = dict(fixed or {})
        mapping = rename or {}
        for key, value in arguments.items():
            result[mapping.get(key, key)] = value
        return result

    return transform


def _asset_search(arguments: dict[str, Any]) -> dict[str, Any]:
    query = arguments.get("query")
    if not isinstance(query, str) or not query:
        raise ConfigError("Missing required argument: query")
    return {"action": "search", "path": "Assets", "search_pattern": query}


def _tests_run(arguments: dict[str, Any]) -> dict[str, Any]:
    mode = arguments.get("mode", "edit")
    mapping = {"edit": "EditMode", "play": "PlayMode"}
    if mode not in mapping:
        raise ConfigError("tests.run mode must be 'edit' or 'play'")
    return {"mode": mapping[mode]}


ADAPTERS = (
    Adapter(
        "scene.hierarchy",
        "Read the active scene hierarchy.",
        "manage_scene",
        "read",
        True,
        {},
        ("unity-mcp-cli scene hierarchy --format json",),
        _fixed(action="get_hierarchy"),
    ),
    Adapter(
        "scene.load",
        "Load a Unity scene by asset path.",
        "manage_scene",
        "write",
        True,
        {"path": {"type": "string", "required": True}},
        ("unity-mcp-cli scene load --path Assets/Scenes/Main.unity",),
        _required("path", fixed={"action": "load"}),
    ),
    Adapter(
        "scene.save",
        "Save the active Unity scene.",
        "manage_scene",
        "write",
        True,
        {},
        ("unity-mcp-cli scene save",),
        _fixed(action="save"),
    ),
    Adapter(
        "gameobject.find",
        "Find GameObjects by name.",
        "find_gameobjects",
        "read",
        True,
        {"name": {"type": "string", "required": True}},
        ("unity-mcp-cli gameobject find --name Player",),
        _required("name", rename={"name": "search_term"}, fixed={"search_method": "by_name"}),
    ),
    Adapter(
        "gameobject.create",
        "Create a GameObject.",
        "manage_gameobject",
        "write",
        True,
        {"name": {"type": "string", "required": True}},
        ("unity-mcp-cli gameobject create --name Player",),
        _required("name", fixed={"action": "create"}),
    ),
    Adapter(
        "gameobject.delete",
        "Delete a GameObject by name, path, or instance ID.",
        "manage_gameobject",
        "write",
        True,
        {"id": {"type": "string", "required": True}},
        ("unity-mcp-cli gameobject delete --id 12345",),
        _required("id", rename={"id": "target"}, fixed={"action": "delete"}),
    ),
    Adapter(
        "asset.search",
        "Search Unity assets using an AssetDatabase query.",
        "manage_asset",
        "read",
        True,
        {"query": {"type": "string", "required": True}},
        ("unity-mcp-cli asset search --query t:Material",),
        _asset_search,
    ),
    Adapter(
        "asset.import",
        "Import an asset path into Unity.",
        "manage_asset",
        "write",
        True,
        {"path": {"type": "string", "required": True}},
        ("unity-mcp-cli asset import --path Assets/Models/Ship.fbx",),
        _required("path", fixed={"action": "import"}),
    ),
    Adapter(
        "editor.play",
        "Enter Play Mode.",
        "manage_editor",
        "write",
        True,
        {},
        ("unity-mcp-cli editor play",),
        _fixed(action="play"),
    ),
    Adapter(
        "editor.pause",
        "Pause Play Mode.",
        "manage_editor",
        "write",
        True,
        {},
        ("unity-mcp-cli editor pause",),
        _fixed(action="pause"),
    ),
    Adapter(
        "editor.stop",
        "Exit Play Mode.",
        "manage_editor",
        "write",
        True,
        {},
        ("unity-mcp-cli editor stop",),
        _fixed(action="stop"),
    ),
    Adapter(
        "tests.run",
        "Start Unity EditMode or PlayMode tests.",
        "run_tests",
        "write",
        True,
        {"mode": {"type": "string", "enum": ["edit", "play"], "default": "edit"}},
        ("unity-mcp-cli tests run --mode edit",),
        _tests_run,
    ),
    Adapter(
        "build.run",
        "Start a Unity player build.",
        "manage_build",
        "write",
        True,
        {"target": {"type": "string", "required": True}},
        ("unity-mcp-cli build run --target windows64",),
        _required("target", fixed={"action": "build"}),
    ),
)

ADAPTER_BY_ID = {adapter.id: adapter for adapter in ADAPTERS}
