from __future__ import annotations

import json
import os
import sys
from contextlib import AsyncExitStack
from datetime import timedelta
from typing import Any

from anyio import BrokenResourceError
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError as SdkMcpError
from pydantic import AnyUrl

from .config import AppConfig
from .errors import McpError, OperationTimeout, UnityToolError
from .output import jsonable


class McpSession:
    def __init__(self, config: AppConfig, *, instance_id: str | None = None) -> None:
        self.config = config
        self.instance_id = instance_id
        self._stack = AsyncExitStack()
        self._session: ClientSession | None = None
        self._tools: dict[str, Any] = {}

    async def __aenter__(self) -> McpSession:
        executable, args = self.config.server.process()
        environment = os.environ.copy()
        environment.update(self.config.server.env)
        environment["UNITY_MCP_STATUS_DIR"] = str(self.config.registry_dir)
        if self.instance_id:
            environment["UNITY_MCP_DEFAULT_INSTANCE"] = self.instance_id
        parameters = StdioServerParameters(
            command=executable,
            args=args,
            env=environment,
            cwd=self.config.server.cwd,
        )
        try:
            read_stream, write_stream = await self._stack.enter_async_context(
                stdio_client(parameters, errlog=sys.stderr)
            )
            self._session = await self._stack.enter_async_context(
                ClientSession(
                    read_stream,
                    write_stream,
                    read_timeout_seconds=timedelta(seconds=self.config.timeout),
                )
            )
            await self._session.initialize()
            await self.refresh_tools()
            return self
        except Exception as exc:
            await self._close_failed_enter()
            if _is_timeout_exception(exc):
                raise OperationTimeout("MCP Server initialization timed out") from exc
            raise McpError(f"Could not start or initialize MCP Server: {exc}") from exc

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        try:
            await self._stack.aclose()
        except Exception as close_error:
            if exc is not None or _only_broken_resource_errors(close_error):
                return None
            raise McpError(f"Could not close MCP session: {close_error}") from close_error

    async def refresh_tools(self) -> list[dict[str, Any]]:
        tools = await self._paginate("list_tools", "tools")
        self._tools = {_compat_value(tool, "name"): tool for tool in tools}
        return [describe_tool(tool) for tool in tools]

    async def list_tools(self, *, include_hidden: bool = True) -> list[dict[str, Any]]:
        if include_hidden:
            await self._activate_all_groups()
        return await self.refresh_tools()

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        session = self._require_session()
        await self._ensure_tool(name)
        try:
            result = await session.call_tool(name, arguments or {})
        except Exception as exc:
            if _is_timeout_exception(exc):
                raise OperationTimeout(f"MCP tool '{name}' timed out") from exc
            raise McpError(f"MCP tool '{name}' could not be called: {exc}") from exc
        value = _tool_result_value(result)
        if bool(_compat_value(result, "isError", "is_error", default=False)):
            raise UnityToolError(f"Unity tool '{name}' failed", details=value)
        if isinstance(value, dict) and value.get("success") is False:
            message = value.get("message") or value.get("error") or f"Unity tool '{name}' failed"
            raise UnityToolError(str(message), details=value)
        return value

    async def list_resources(self) -> list[dict[str, Any]]:
        resources = await self._paginate("list_resources", "resources")
        return [jsonable(item) for item in resources]

    async def list_resource_templates(self) -> list[dict[str, Any]]:
        templates = await self._paginate(
            "list_resource_templates", "resourceTemplates", "resource_templates"
        )
        return [jsonable(item) for item in templates]

    async def read_resource(self, uri: str) -> Any:
        session = self._require_session()
        try:
            result = await session.read_resource(AnyUrl(uri))
        except Exception as exc:
            if _is_timeout_exception(exc):
                raise OperationTimeout(f"Reading resource '{uri}' timed out") from exc
            raise McpError(f"Could not read resource '{uri}': {exc}") from exc
        contents = [
            _resource_content_value(item) for item in _compat_value(result, "contents", default=[])
        ]
        return contents[0] if len(contents) == 1 else contents

    async def list_prompts(self) -> list[dict[str, Any]]:
        prompts = await self._paginate("list_prompts", "prompts")
        return [jsonable(item) for item in prompts]

    async def get_prompt(self, name: str, arguments: dict[str, str] | None = None) -> Any:
        session = self._require_session()
        try:
            result = await session.get_prompt(name, arguments)
        except Exception as exc:
            if _is_timeout_exception(exc):
                raise OperationTimeout(f"Getting prompt '{name}' timed out") from exc
            raise McpError(f"Could not get prompt '{name}': {exc}") from exc
        return jsonable(result)

    async def _paginate(self, method_name: str, *field_names: str) -> list[Any]:
        session = self._require_session()
        method = getattr(session, method_name)
        values: list[Any] = []
        cursor: str | None = None
        try:
            while True:
                result = await method(cursor)
                page = _compat_value(result, *field_names, default=[])
                values.extend(page)
                cursor = _compat_value(result, "nextCursor", "next_cursor")
                if not cursor:
                    return values
        except Exception as exc:
            if _is_timeout_exception(exc):
                raise OperationTimeout(f"MCP {method_name} timed out") from exc
            raise McpError(f"MCP {method_name} failed: {exc}") from exc

    async def _ensure_tool(self, name: str) -> None:
        if name in self._tools:
            return
        if "manage_tools" not in self._tools:
            raise McpError(f"MCP tool '{name}' was not advertised by the Server")
        groups = await self._call_meta_tool("manage_tools", {"action": "list_groups"})
        for group in _group_entries(groups):
            if name in group.get("tools", []):
                await self._call_meta_tool(
                    "manage_tools", {"action": "activate", "group": group.get("name")}
                )
                await self.refresh_tools()
                if name in self._tools:
                    return
                break
        raise McpError(f"MCP tool '{name}' was not advertised by the Server")

    async def _activate_all_groups(self) -> None:
        if "manage_tools" not in self._tools:
            return
        groups = await self._call_meta_tool("manage_tools", {"action": "list_groups"})
        for group in _group_entries(groups):
            if not group.get("enabled") and group.get("name"):
                await self._call_meta_tool(
                    "manage_tools", {"action": "activate", "group": group["name"]}
                )
        await self.refresh_tools()

    async def _call_meta_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        session = self._require_session()
        result = await session.call_tool(name, arguments)
        value = _tool_result_value(result)
        if bool(_compat_value(result, "isError", "is_error", default=False)):
            raise McpError(f"MCP meta-tool '{name}' failed", details=value)
        return value

    def _require_session(self) -> ClientSession:
        if self._session is None:
            raise McpError("MCP session is not initialized")
        return self._session

    async def _close_failed_enter(self) -> None:
        try:
            await self._stack.aclose()
        except Exception:
            pass


def describe_tool(tool: Any) -> dict[str, Any]:
    raw_annotations = _compat_value(tool, "annotations")
    annotations = jsonable(raw_annotations) if raw_annotations else {}
    read_only = bool(annotations.get("readOnlyHint")) if isinstance(annotations, dict) else False
    return {
        "id": _compat_value(tool, "name"),
        "description": _compat_value(tool, "description", default="") or "",
        "sideEffects": "read" if read_only else "unknown",
        "requiresEditor": _compat_value(tool, "name")
        not in {"manage_tools", "set_active_instance"},
        "arguments": jsonable(_compat_value(tool, "inputSchema", "input_schema", default={})),
        "output": jsonable(_compat_value(tool, "outputSchema", "output_schema", default={})),
        "examples": [],
        "source": {"kind": "mcp", "tool": _compat_value(tool, "name")},
    }


def _tool_result_value(result: Any) -> Any:
    structured = _compat_value(result, "structuredContent", "structured_content")
    if structured is not None:
        return jsonable(structured)
    contents = [_content_value(item) for item in _compat_value(result, "content", default=[])]
    return contents[0] if len(contents) == 1 else contents


def _content_value(content: Any) -> Any:
    text = _compat_value(content, "text")
    if text is not None:
        return _parse_json_text(text)
    return jsonable(content)


def _resource_content_value(content: Any) -> Any:
    text = _compat_value(content, "text")
    if text is not None:
        return _parse_json_text(text)
    blob = _compat_value(content, "blob")
    if blob is not None:
        return {
            "uri": str(_compat_value(content, "uri", default="")),
            "mimeType": _compat_value(content, "mimeType", "mime_type"),
            "blob": blob,
        }
    return jsonable(content)


def _parse_json_text(value: str) -> Any:
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def _group_entries(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and isinstance(value.get("groups"), list):
        return [item for item in value["groups"] if isinstance(item, dict)]
    return []


def _compat_value(value: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(value, dict) and name in value:
            return value[name]
        if hasattr(value, name):
            return getattr(value, name)
    return default


def _is_timeout_exception(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    if isinstance(exc, SdkMcpError):
        error = getattr(exc, "error", None)
        return getattr(error, "code", None) == 408 or str(exc).casefold().startswith("timed out")
    nested = getattr(exc, "exceptions", None)
    if isinstance(nested, tuple):
        return any(_is_timeout_exception(item) for item in nested)
    return False


def _only_broken_resource_errors(exc: BaseException) -> bool:
    if isinstance(exc, BrokenResourceError):
        return True
    nested = getattr(exc, "exceptions", None)
    return bool(nested) and all(_only_broken_resource_errors(item) for item in nested)
