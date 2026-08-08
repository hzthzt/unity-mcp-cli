from __future__ import annotations

import pytest
from fakes import FakeSession

from unity_mcp_cli.adapters import ADAPTER_BY_ID, ADAPTERS
from unity_mcp_cli.commands import (
    describe_command,
    invocation_plan,
    invoke_command,
    list_commands,
    search_commands,
)
from unity_mcp_cli.errors import ConfigError

TRANSFORM_CASES = [
    ("scene.hierarchy", {}, {"action": "get_hierarchy"}),
    ("scene.load", {"path": "Assets/Main.unity"}, {"action": "load", "path": "Assets/Main.unity"}),
    ("scene.save", {}, {"action": "save"}),
    (
        "gameobject.find",
        {"name": "Player"},
        {"search_term": "Player", "search_method": "by_name"},
    ),
    ("gameobject.create", {"name": "Player"}, {"action": "create", "name": "Player"}),
    ("gameobject.delete", {"id": "12345"}, {"action": "delete", "target": "12345"}),
    (
        "asset.search",
        {"query": "t:Material"},
        {"action": "search", "path": "Assets", "search_pattern": "t:Material"},
    ),
    ("asset.import", {"path": "Assets/Ship.fbx"}, {"action": "import", "path": "Assets/Ship.fbx"}),
    ("editor.play", {}, {"action": "play"}),
    ("editor.pause", {}, {"action": "pause"}),
    ("editor.stop", {}, {"action": "stop"}),
    ("tests.run", {"mode": "edit"}, {"mode": "EditMode"}),
    ("tests.run", {"mode": "play"}, {"mode": "PlayMode"}),
    ("build.run", {"target": "windows64"}, {"action": "build", "target": "windows64"}),
]


@pytest.mark.parametrize("command_id,arguments,expected", TRANSFORM_CASES)
def test_adapter_argument_mapping(command_id, arguments, expected):
    adapter = ADAPTER_BY_ID[command_id]
    assert adapter.transform(arguments) == expected


def test_adapter_tool_names():
    expected_tools = {
        "scene.hierarchy": "manage_scene",
        "scene.load": "manage_scene",
        "scene.save": "manage_scene",
        "gameobject.find": "find_gameobjects",
        "gameobject.create": "manage_gameobject",
        "gameobject.delete": "manage_gameobject",
        "asset.search": "manage_asset",
        "asset.import": "manage_asset",
        "editor.play": "manage_editor",
        "editor.pause": "manage_editor",
        "editor.stop": "manage_editor",
        "tests.run": "run_tests",
        "build.run": "manage_build",
    }
    for command_id, tool in expected_tools.items():
        assert ADAPTER_BY_ID[command_id].tool == tool


@pytest.mark.parametrize(
    "command_id",
    [
        "scene.load",
        "gameobject.find",
        "gameobject.create",
        "gameobject.delete",
        "asset.search",
        "asset.import",
        "build.run",
    ],
)
def test_missing_required_argument_raises(command_id):
    with pytest.raises(ConfigError, match="Missing required argument"):
        ADAPTER_BY_ID[command_id].transform({})


def test_asset_search_requires_string_query():
    adapter = ADAPTER_BY_ID["asset.search"]
    with pytest.raises(ConfigError, match="Missing required argument: query"):
        adapter.transform({"query": ""})
    with pytest.raises(ConfigError, match="Missing required argument: query"):
        adapter.transform({"query": 42})


def test_tests_run_mode_validation():
    adapter = ADAPTER_BY_ID["tests.run"]
    assert adapter.transform({"mode": "edit"}) == {"mode": "EditMode"}
    with pytest.raises(ConfigError, match="must be 'edit' or 'play'"):
        adapter.transform({"mode": "batch"})


def test_all_adapters_registered():
    assert len(ADAPTERS) == len(ADAPTER_BY_ID)
    assert set(ADAPTER_BY_ID) == {adapter.id for adapter in ADAPTERS}


def test_adapter_describe_shape():
    adapter = ADAPTER_BY_ID["scene.hierarchy"]
    info = adapter.describe()
    assert info == {
        "id": "scene.hierarchy",
        "description": "Read the active scene hierarchy.",
        "sideEffects": "read",
        "requiresEditor": True,
        "arguments": {},
        "output": {"type": "object"},
        "examples": ["unity-mcp-cli scene hierarchy --format json"],
        "source": {"kind": "adapter", "tool": "manage_scene"},
    }


def test_write_adapters_require_editor():
    for adapter in ADAPTERS:
        assert adapter.requires_editor is True


def test_invocation_plan_for_adapter():
    plan = invocation_plan("gameobject.find", {"name": "Player"})
    assert plan == {
        "command": "gameobject.find",
        "tool": "find_gameobjects",
        "arguments": {"search_term": "Player", "search_method": "by_name"},
        "source": "adapter",
        "sideEffects": "read",
    }


def test_invocation_plan_for_dynamic_tool():
    plan = invocation_plan("some_mcp_tool", {"a": 1})
    assert plan == {
        "command": "some_mcp_tool",
        "tool": "some_mcp_tool",
        "arguments": {"a": 1},
        "source": "mcp",
    }


@pytest.mark.asyncio
async def test_invoke_command_passthrough():
    session = FakeSession()
    result = await invoke_command(session, "some_tool", {"a": 1})
    assert session.calls == [("some_tool", {"a": 1})]
    assert result == {"ok": "some_tool", "arguments": {"a": 1}}


@pytest.mark.asyncio
async def test_invoke_command_verify_gameobject_create():
    session = FakeSession()
    result = await invoke_command(session, "gameobject.create", {"name": "Player"}, verify=True)
    assert session.calls == [
        ("manage_gameobject", {"action": "create", "name": "Player"}),
        ("find_gameobjects", {"search_term": "Player", "search_method": "by_name"}),
    ]
    assert result["verification"]["arguments"] == {
        "search_term": "Player",
        "search_method": "by_name",
    }


@pytest.mark.asyncio
async def test_invoke_command_verify_editor_state():
    session = FakeSession()
    result = await invoke_command(session, "editor.play", {}, verify=True)
    assert session.calls == [("manage_editor", {"action": "play"})]
    assert session.reads == ["mcpforunity://editor/state"]
    assert result["verification"] == {"uri": "mcpforunity://editor/state"}


@pytest.mark.asyncio
async def test_invoke_command_verify_read_command_is_noop():
    session = FakeSession()
    result = await invoke_command(session, "scene.hierarchy", {}, verify=True)
    assert session.calls == [("manage_scene", {"action": "get_hierarchy"})]
    assert result["verification"] == {
        "performed": False,
        "reason": "No verification is defined for this command",
    }


@pytest.mark.asyncio
async def test_list_commands_merges_adapters_and_dynamic_tools():
    session = FakeSession()
    session.tools = [
        {
            "id": "dynamic_tool",
            "description": "A dynamic tool",
            "sideEffects": "unknown",
            "requiresEditor": True,
            "arguments": {"type": "object"},
            "output": {},
            "examples": [],
            "source": {"kind": "mcp", "tool": "dynamic_tool"},
        }
    ]
    result = await list_commands(session)
    ids = [item["id"] for item in result]
    assert "scene.hierarchy" in ids
    assert "dynamic_tool" in ids
    assert ids.index("scene.hierarchy") < ids.index("dynamic_tool")


@pytest.mark.asyncio
async def test_search_commands_matches_id_and_description():
    session = FakeSession()
    session.tools = [
        {
            "id": "editor_set_speed",
            "description": "Set the time scale",
            "sideEffects": "write",
            "requiresEditor": True,
            "arguments": {},
            "output": {},
            "examples": [],
            "source": {"kind": "mcp", "tool": "editor_set_speed"},
        }
    ]
    by_id = await search_commands(session, "speed")
    assert [item["id"] for item in by_id] == ["editor_set_speed"]
    by_description = await search_commands(session, "time scale")
    assert [item["id"] for item in by_description] == ["editor_set_speed"]
    assert await search_commands(session, "zzz") == []


@pytest.mark.asyncio
async def test_describe_command_adapter_and_dynamic():
    session = FakeSession()
    session.tools = [
        {
            "id": "dynamic_tool",
            "description": "Dynamic",
            "sideEffects": "unknown",
            "requiresEditor": True,
            "arguments": {},
            "output": {},
            "examples": [],
            "source": {"kind": "mcp", "tool": "dynamic_tool"},
        }
    ]
    assert (await describe_command(session, "scene.save"))["id"] == "scene.save"
    assert (await describe_command(session, "dynamic_tool"))["id"] == "dynamic_tool"
    with pytest.raises(ConfigError, match="Unknown command id"):
        await describe_command(session, "missing_tool")
