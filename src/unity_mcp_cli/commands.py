from __future__ import annotations

from typing import Any

from .adapters import ADAPTER_BY_ID, ADAPTERS, Adapter
from .errors import ConfigError
from .session import McpSession


async def list_commands(session: McpSession) -> list[dict[str, Any]]:
    dynamic = await session.list_tools(include_hidden=True)
    return [adapter.describe() for adapter in ADAPTERS] + dynamic


async def search_commands(session: McpSession, keyword: str) -> list[dict[str, Any]]:
    needle = keyword.casefold()
    return [
        item
        for item in await list_commands(session)
        if needle in item["id"].casefold() or needle in item["description"].casefold()
    ]


async def describe_command(session: McpSession, command_id: str) -> dict[str, Any]:
    adapter = ADAPTER_BY_ID.get(command_id)
    if adapter:
        return adapter.describe()
    for command in await session.list_tools(include_hidden=True):
        if command["id"] == command_id:
            return command
    raise ConfigError(f"Unknown command id '{command_id}'")


def invocation_plan(command_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    adapter = ADAPTER_BY_ID.get(command_id)
    if not adapter:
        return {
            "command": command_id,
            "tool": command_id,
            "arguments": arguments,
            "source": "mcp",
        }
    return {
        "command": command_id,
        "tool": adapter.tool,
        "arguments": adapter.transform(arguments),
        "source": "adapter",
        "sideEffects": adapter.side_effects,
    }


async def invoke_command(
    session: McpSession,
    command_id: str,
    arguments: dict[str, Any],
    *,
    verify: bool = False,
) -> Any:
    plan = invocation_plan(command_id, arguments)
    result = await session.call_tool(plan["tool"], plan["arguments"])
    if not verify:
        return result
    verification = await _verify(session, ADAPTER_BY_ID.get(command_id), arguments, result)
    return {"result": result, "verification": verification}


async def _verify(
    session: McpSession,
    adapter: Adapter | None,
    arguments: dict[str, Any],
    result: Any,
) -> Any:
    if adapter is None or adapter.side_effects == "read":
        return {"performed": False, "reason": "No verification is defined for this command"}
    if adapter.id in {"scene.load", "scene.save"}:
        return await session.call_tool("manage_scene", {"action": "get_active"})
    if adapter.id == "gameobject.create":
        return await session.call_tool(
            "find_gameobjects",
            {"search_term": arguments["name"], "search_method": "by_name"},
        )
    if adapter.id == "gameobject.delete":
        return await session.call_tool(
            "find_gameobjects",
            {"search_term": arguments["id"], "search_method": "by_id"},
        )
    if adapter.id == "asset.import":
        return await session.call_tool(
            "manage_asset", {"action": "get_info", "path": arguments["path"]}
        )
    if adapter.id.startswith("editor."):
        return await session.read_resource("mcpforunity://editor/state")
    if adapter.id == "build.run":
        return await session.call_tool("manage_build", {"action": "status"})
    if adapter.id == "tests.run":
        job_id = _find_job_id(result)
        if job_id:
            return await session.call_tool("get_test_job", {"job_id": job_id})
    return {"performed": False, "reason": "The command result is the verification boundary"}


def _find_job_id(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    direct = value.get("job_id")
    if direct:
        return str(direct)
    data = value.get("data")
    if isinstance(data, dict) and data.get("job_id"):
        return str(data["job_id"])
    return None
