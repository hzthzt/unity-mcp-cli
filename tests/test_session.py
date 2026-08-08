from __future__ import annotations

import dataclasses
import json
import sys
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from mcp.types import (
    BlobResourceContents,
    CallToolResult,
    TextResourceContents,
    Tool,
)

from unity_mcp_cli.config import AppConfig, ServerConfig
from unity_mcp_cli.errors import McpError, OperationTimeout, UnityToolError
from unity_mcp_cli.output import jsonable
from unity_mcp_cli.session import (
    McpSession,
    _group_entries,
    _resource_content_value,
    _tool_result_value,
    describe_tool,
)

FAKE_MCP_SERVER = str(Path(__file__).resolve().parent / "fake_mcp_server.py")


def _server_config(
    tmp_path: Path,
    behavior: dict[str, Any],
    *,
    timeout: float = 10.0,
    env: dict[str, str] | None = None,
    server: ServerConfig | None = None,
    registry_dir: Path | None = None,
) -> AppConfig:
    behavior_path = tmp_path / "behavior.json"
    behavior_path.write_text(json.dumps(behavior), encoding="utf-8")
    server_env = {"FAKE_MCP_BEHAVIOR": str(behavior_path)}
    if env:
        server_env.update(env)
    if server is None:
        server = ServerConfig(
            executable=sys.executable,
            args=(FAKE_MCP_SERVER,),
            env=server_env,
        )
    return AppConfig(
        profile="default",
        server=server,
        project=None,
        instance=None,
        registry_dir=registry_dir or (tmp_path / "registry"),
        timeout=timeout,
    )


class _Mode(Enum):
    FAST = "fast"


@dataclasses.dataclass
class _Thing:
    name: str
    count: int


def test_describe_tool_with_full_schema():
    tool = Tool(
        name="echo",
        description="Echo input",
        inputSchema={"type": "object", "properties": {"message": {"type": "string"}}},
        outputSchema={"type": "object"},
        annotations={"readOnlyHint": True},
    )
    info = describe_tool(tool)
    assert info["id"] == "echo"
    assert info["description"] == "Echo input"
    assert info["sideEffects"] == "read"
    assert info["requiresEditor"] is True
    assert info["arguments"] == {
        "type": "object",
        "properties": {"message": {"type": "string"}},
    }
    assert info["output"] == {"type": "object"}
    assert info["examples"] == []
    assert info["source"] == {"kind": "mcp", "tool": "echo"}


def test_describe_tool_meta_tools_do_not_require_editor():
    for name in ("manage_tools", "set_active_instance"):
        tool = Tool(name=name, description="", inputSchema={"type": "object"})
        assert describe_tool(tool)["requiresEditor"] is False


def test_describe_tool_minimal_schema():
    tool = SimpleNamespace(
        name="minimal",
        description=None,
        inputSchema={"type": "object"},
        outputSchema=None,
        annotations=None,
    )
    info = describe_tool(tool)
    assert info["description"] == ""
    assert info["sideEffects"] == "unknown"
    assert info["output"] is None


def test_describe_tool_legacy_dict_schema():
    tool = {
        "name": "legacy",
        "description": "Legacy tool",
        "input_schema": {"type": "object"},
        "output_schema": {"type": "string"},
        "annotations": {"readOnlyHint": True},
    }
    info = describe_tool(tool)
    assert info["id"] == "legacy"
    assert info["arguments"] == {"type": "object"}
    assert info["output"] == {"type": "string"}
    assert info["sideEffects"] == "read"


def test_describe_tool_dict_without_schema_fields():
    info = describe_tool({"name": "bare"})
    assert info["id"] == "bare"
    assert info["arguments"] == {}
    assert info["output"] == {}


def test_describe_tool_write_side_effects():
    tool = Tool(name="mutate", description="", inputSchema={"type": "object"})
    assert describe_tool(tool)["sideEffects"] == "unknown"


def test_tool_result_structured_content_wins():
    result = CallToolResult(
        content=[{"type": "text", "text": "ignored"}],
        structuredContent={"ok": True},
    )
    assert _tool_result_value(result) == {"ok": True}


def test_tool_result_single_text_json_parsed():
    result = CallToolResult(content=[{"type": "text", "text": '{"a": 1}'}])
    assert _tool_result_value(result) == {"a": 1}


def test_tool_result_single_text_plain():
    result = CallToolResult(content=[{"type": "text", "text": "hello world"}])
    assert _tool_result_value(result) == "hello world"


def test_tool_result_multiple_contents():
    result = CallToolResult(content=[{"type": "text", "text": "1"}, {"type": "text", "text": "2"}])
    assert _tool_result_value(result) == [1, 2]


def test_resource_content_text_and_blob():
    text = TextResourceContents(uri="test://a", text='{"state": "ok"}')
    assert _resource_content_value(text) == {"state": "ok"}
    blob = BlobResourceContents(uri="test://b", blob=b"\x00\x01")
    assert _resource_content_value(blob) == {
        "uri": "test://b",
        "mimeType": None,
        "blob": blob.blob,
    }


def test_jsonable_conversions():
    assert jsonable(_Mode.FAST) == "fast"
    assert jsonable(datetime(2026, 1, 2, 3, 4, 5)) == "2026-01-02T03:04:05"
    assert jsonable(date(2026, 1, 2)) == "2026-01-02"
    assert jsonable(Path("C:/x")) == str(Path("C:/x"))
    assert jsonable(_Thing("n", 2)) == {"name": "n", "count": 2}
    assert jsonable({"1": 1}) == {"1": 1}
    assert jsonable({"nested": {"a": [1, 2]}}) == {"nested": {"a": [1, 2]}}
    assert jsonable(Tool(name="t", description="", inputSchema={"type": "object"}))["name"] == "t"
    plain = object()
    assert jsonable(plain) == str(plain)


class _PagingResult:
    def __init__(self, field_name: str, values: list[Any], next_cursor: str | None) -> None:
        setattr(self, field_name, values)
        self.nextCursor = next_cursor


class _PagingSession:
    def __init__(self, pages: list[_PagingResult]) -> None:
        self.pages = list(pages)
        self.cursors: list[str | None] = []

    async def list_tools(self, cursor: str | None) -> _PagingResult:
        self.cursors.append(cursor)
        return self.pages.pop(0)


def _bare_session(fake: Any) -> McpSession:
    session = object.__new__(McpSession)
    session._session = fake
    return session


@pytest.mark.asyncio
async def test_paginate_follows_next_cursor():
    fake = _PagingSession(
        [
            _PagingResult("tools", ["a"], "page-2"),
            _PagingResult("tools", ["b"], None),
        ]
    )
    session = _bare_session(fake)
    assert await McpSession._paginate(session, "list_tools", "tools") == ["a", "b"]
    assert fake.cursors == [None, "page-2"]


@pytest.mark.asyncio
async def test_paginate_single_page():
    fake = _PagingSession([_PagingResult("tools", ["a", "b"], None)])
    session = _bare_session(fake)
    assert await McpSession._paginate(session, "list_tools", "tools") == ["a", "b"]


@pytest.mark.asyncio
async def test_paginate_wraps_timeout():
    class SlowSession:
        async def list_tools(self, cursor: str | None) -> None:
            raise TimeoutError("slow")

    with pytest.raises(OperationTimeout, match="timed out"):
        await McpSession._paginate(_bare_session(SlowSession()), "list_tools", "tools")


@pytest.mark.asyncio
async def test_paginate_wraps_errors():
    class BrokenSession:
        async def list_tools(self, cursor: str | None) -> None:
            raise RuntimeError("broken")

    with pytest.raises(McpError, match="failed"):
        await McpSession._paginate(_bare_session(BrokenSession()), "list_tools", "tools")


def test_group_entries():
    assert _group_entries({"groups": [{"name": "a"}, "not-dict"]}) == [{"name": "a"}]
    assert _group_entries({"groups": []}) == []
    assert _group_entries("nope") == []


def test_require_session_before_initialization():
    session = McpSession.__new__(McpSession)
    session._session = None
    with pytest.raises(McpError, match="not initialized"):
        session._require_session()


@pytest.mark.asyncio
async def test_mcp_session_full_surface(tmp_path):
    behavior = {
        "tools": [
            {
                "name": "echo",
                "description": "Echo input",
                "inputSchema": {"type": "object", "properties": {"message": {"type": "string"}}},
                "outputSchema": {"type": "object"},
                "annotations": {"readOnlyHint": True},
            },
            {"name": "manage_tools", "inputSchema": {"type": "object"}},
        ],
        "groups": [{"name": "advanced", "enabled": False, "tools": ["extra_tool"]}],
        "resources": [{"uri": "test://state", "name": "State"}],
        "resourceTemplates": [{"uriTemplate": "test://{id}", "name": "Template"}],
        "prompts": [{"name": "greet", "description": "Greet the caller"}],
        "callTool": {
            "echo": {
                "content": [{"type": "text", "text": "ignored"}],
                "structuredContent": {"message": "pong"},
            },
            "extra_tool": {"content": [{"type": "text", "text": '{"extra": true}'}]},
        },
        "readResource": {
            "test://state": {"contents": [{"uri": "test://state", "text": '{"compiling": false}'}]}
        },
        "getPrompt": {
            "greet": {"messages": [{"role": "user", "content": {"type": "text", "text": "hi"}}]}
        },
    }
    config = _server_config(tmp_path, behavior)
    async with McpSession(config, instance_id="Game@abc") as session:
        tools = await session.list_tools(include_hidden=True)
        tool_ids = {item["id"] for item in tools}
        assert {"echo", "manage_tools", "extra_tool"} <= tool_ids

        assert await session.call_tool("echo", {"message": "hi"}) == {"message": "pong"}
        assert await session.call_tool("extra_tool", {}) == {"extra": True}

        resources = await session.list_resources()
        assert resources[0]["uri"] == "test://state"
        templates = await session.list_resource_templates()
        assert templates[0]["uriTemplate"] == "test://{id}"
        assert await session.read_resource("test://state") == {"compiling": False}

        prompts = await session.list_prompts()
        assert prompts[0]["name"] == "greet"
        prompt = await session.get_prompt("greet", {"name": "world"})
        assert prompt["messages"][0]["role"] == "user"
        assert prompt["messages"][0]["content"]["text"] == "hi"


@pytest.mark.asyncio
async def test_mcp_session_pagination(tmp_path):
    tools = [{"name": f"tool_{index}", "inputSchema": {"type": "object"}} for index in range(3)]
    behavior = {"tools": tools, "toolsPageSize": 1}
    config = _server_config(tmp_path, behavior)
    async with McpSession(config) as session:
        tool_ids = [item["id"] for item in await session.list_tools()]
    assert tool_ids == ["tool_0", "tool_1", "tool_2"]


@pytest.mark.asyncio
async def test_mcp_session_explicit_subprocess_parameters(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    log_path = tmp_path / "server-log.jsonl"
    behavior = {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}
    config = _server_config(
        tmp_path,
        behavior,
        env={"FAKE_MCP_LOG": str(log_path), "FAKE_CONFIG_VAR": "custom-value"},
        registry_dir=tmp_path / "custom-registry",
    )
    server = ServerConfig(
        executable=sys.executable,
        args=(FAKE_MCP_SERVER,),
        env=config.server.env,
        cwd=cwd,
    )
    config = AppConfig(
        profile=config.profile,
        server=server,
        project=None,
        instance="Game@hash",
        registry_dir=tmp_path / "custom-registry",
        timeout=config.timeout,
    )
    async with McpSession(config, instance_id="Game@hash"):
        pass
    record = json.loads(log_path.read_text(encoding="utf-8"))
    assert record["argv"] == [FAKE_MCP_SERVER]
    assert record["cwd"] == str(cwd)
    assert record["env"]["FAKE_CONFIG_VAR"] == "custom-value"
    assert record["env"]["UNITY_MCP_STATUS_DIR"] == str(tmp_path / "custom-registry")
    assert record["env"]["UNITY_MCP_DEFAULT_INSTANCE"] == "Game@hash"


@pytest.mark.asyncio
async def test_mcp_session_script_mode_passes_extra_args(tmp_path):
    log_path = tmp_path / "server-log.jsonl"
    behavior = {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}
    config = _server_config(tmp_path, behavior, env={"FAKE_MCP_LOG": str(log_path)})
    script_server = ServerConfig(
        executable="ignored",
        python=sys.executable,
        script=FAKE_MCP_SERVER,
        args=("--transport", "stdio"),
        env=config.server.env,
    )
    config = AppConfig(
        profile="default",
        server=script_server,
        project=None,
        instance=None,
        registry_dir=tmp_path / "registry",
        timeout=config.timeout,
    )
    async with McpSession(config):
        pass
    record = json.loads(log_path.read_text(encoding="utf-8"))
    assert record["argv"] == [FAKE_MCP_SERVER, "--transport", "stdio"]


@pytest.mark.asyncio
async def test_call_tool_is_error_raises_unity_error(tmp_path):
    behavior = {
        "tools": [{"name": "fail", "inputSchema": {"type": "object"}}],
        "callTool": {"fail": {"isError": True, "content": [{"type": "text", "text": "boom"}]}},
    }
    config = _server_config(tmp_path, behavior)
    async with McpSession(config) as session:
        with pytest.raises(UnityToolError, match="Unity tool 'fail' failed") as exc:
            await session.call_tool("fail", {})
    assert exc.value.details == "boom"


@pytest.mark.asyncio
async def test_call_tool_success_false_raises_unity_error(tmp_path):
    behavior = {
        "tools": [{"name": "deny", "inputSchema": {"type": "object"}}],
        "callTool": {
            "deny": {
                "content": [{"type": "text", "text": '{"success": false, "message": "denied"}'}]
            }
        },
    }
    config = _server_config(tmp_path, behavior)
    async with McpSession(config) as session:
        with pytest.raises(UnityToolError, match="denied") as exc:
            await session.call_tool("deny", {})
    assert exc.value.details == {"success": False, "message": "denied"}


@pytest.mark.asyncio
async def test_call_tool_not_advertised(tmp_path):
    behavior = {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}
    config = _server_config(tmp_path, behavior)
    async with McpSession(config) as session:
        with pytest.raises(McpError, match="was not advertised"):
            await session.call_tool("missing_tool", {})


@pytest.mark.asyncio
async def test_call_tool_jsonrpc_error(tmp_path):
    behavior = {
        "tools": [{"name": "explode", "inputSchema": {"type": "object"}}],
        "callTool": {"explode": {"error": {"code": -32000, "message": "exploded"}}},
    }
    config = _server_config(tmp_path, behavior)
    async with McpSession(config) as session:
        with pytest.raises(McpError, match="could not be called") as exc:
            await session.call_tool("explode", {})
    assert "exploded" in str(exc.value)


@pytest.mark.asyncio
async def test_read_resource_unknown_uri(tmp_path):
    behavior = {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}
    config = _server_config(tmp_path, behavior)
    async with McpSession(config) as session:
        with pytest.raises(McpError, match="Could not read resource"):
            await session.read_resource("test://missing")


@pytest.mark.asyncio
async def test_get_prompt_unknown_name(tmp_path):
    behavior = {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}
    config = _server_config(tmp_path, behavior)
    async with McpSession(config) as session:
        with pytest.raises(McpError, match="Could not get prompt"):
            await session.get_prompt("missing")


@pytest.mark.asyncio
async def test_session_startup_failure(tmp_path):
    config = _server_config(
        tmp_path,
        {},
        server=ServerConfig(executable=str(tmp_path / "missing.exe")),
    )
    with pytest.raises(McpError, match="Could not start or initialize MCP Server"):
        async with McpSession(config):
            pass


@pytest.mark.asyncio
async def test_call_tool_timeout_should_raise_operation_timeout(tmp_path):
    behavior = {
        "tools": [{"name": "slow", "inputSchema": {"type": "object"}}],
        "callTool": {"slow": {"delay": 2.0, "content": [{"type": "text", "text": "late"}]}},
    }
    config = _server_config(tmp_path, behavior, timeout=0.3)
    async with McpSession(config) as session:
        with pytest.raises(OperationTimeout):
            await session.call_tool("slow", {})


@pytest.mark.asyncio
async def test_session_initialize_timeout_should_raise_operation_timeout(tmp_path):
    behavior = {
        "tools": [{"name": "echo", "inputSchema": {"type": "object"}}],
        "initializeDelay": 2.0,
    }
    config = _server_config(tmp_path, behavior, timeout=0.3)
    with pytest.raises(OperationTimeout):
        async with McpSession(config):
            pass
