"""Fake MCP stdio server used by the test suite.

Speaks newline-delimited JSON-RPC 2.0 over stdio, mirroring the framing used
by the mcp SDK's stdio transport. Behavior is loaded from a JSON file whose
path is supplied through the ``FAKE_MCP_BEHAVIOR`` environment variable; the
server additionally records its argv/environment/cwd into the file named by
``FAKE_MCP_LOG`` (when set) so tests can assert explicit subprocess parameters.

Behavior file schema (all keys optional):

    {
      "tools": [{"name", "description", "inputSchema", "outputSchema", "annotations"}],
      "toolsPageSize": int,                 # enables two-page pagination
      "groups": [{"name", "enabled", "tools": [..]}],  # for manage_tools
      "resources": [{"uri", "name"}],
      "resourceTemplates": [{"uriTemplate", "name"}],
      "prompts": [{"name", "description"}],
      "callTool": {
          "<tool>": {
              "content": [...], "structuredContent": {...}, "isError": bool,
              "delay": float, "error": {"code", "message"}
          }
      },
      "readResource": {"<uri>": {"contents": [...]}},
      "getPrompt": {"<name>": {"messages": [...]}},
      "initializeDelay": float
    }
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any

LATEST_PROTOCOL_VERSION = "2025-11-25"


class JsonRpcError(Exception):
    def __init__(self, value: dict[str, Any]) -> None:
        super().__init__(value.get("message", "fake server error"))
        self.value = value


def _log(payload: Any) -> None:
    path = os.environ.get("FAKE_MCP_LOG")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, sort_keys=True) + "\n")


def _load_behavior() -> dict[str, Any]:
    path = os.environ.get("FAKE_MCP_BEHAVIOR")
    if not path:
        return {}
    with open(path, encoding="utf-8") as handle:
        value = json.load(handle)
    return value if isinstance(value, dict) else {}


def _tools_page(
    state: dict[str, Any], behavior: dict[str, Any], cursor: str | None
) -> dict[str, Any]:
    tools = state["tools"]
    page_size = int(behavior.get("toolsPageSize") or 0)
    if not page_size:
        return {"tools": tools}
    if cursor == "page-2":
        return {"tools": tools[page_size:]}
    result: dict[str, Any] = {"tools": tools[:page_size]}
    if len(tools) > page_size:
        result["nextCursor"] = "page-2"
    return result


def _handle_tools_call(
    params: dict[str, Any], state: dict[str, Any], behavior: dict[str, Any]
) -> dict[str, Any]:
    name = params.get("name", "")
    arguments = params.get("arguments") or {}
    if name == "manage_tools":
        action = arguments.get("action")
        if action == "list_groups":
            return _text_result({"groups": state["groups"]})
        if action == "activate":
            group_name = arguments.get("group")
            for group in state["groups"]:
                if group.get("name") == group_name:
                    group["enabled"] = True
                    for tool_name in reversed(group.get("tools") or []):
                        if not any(item.get("name") == tool_name for item in state["tools"]):
                            state["tools"].insert(
                                0,
                                {"name": tool_name, "inputSchema": {"type": "object"}},
                            )
                    break
            return _text_result({"success": True})
        return _text_result({"success": False, "message": f"Unknown manage_tools action: {action}"})
    spec = dict(behavior.get("callTool", {}).get(name, {}))
    delay = float(spec.get("delay") or 0)
    if delay:
        time.sleep(delay)
    if "error" in spec:
        raise JsonRpcError(dict(spec["error"]))
    result: dict[str, Any] = {
        "content": spec.get("content", [{"type": "text", "text": "{}"}]),
    }
    if "structuredContent" in spec:
        result["structuredContent"] = spec["structuredContent"]
    if spec.get("isError"):
        result["isError"] = True
    return result


def _text_result(value: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(value)}]}


def _handle_read_resource(params: dict[str, Any], behavior: dict[str, Any]) -> dict[str, Any]:
    uri = params.get("uri", "")
    value = behavior.get("readResource", {}).get(uri)
    if value is None:
        raise JsonRpcError({"code": -32602, "message": f"Unknown resource '{uri}'"})
    return value


def _handle_get_prompt(params: dict[str, Any], behavior: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name", "")
    value = behavior.get("getPrompt", {}).get(name)
    if value is None:
        raise JsonRpcError({"code": -32602, "message": f"Unknown prompt '{name}'"})
    return value


def _dispatch(
    method: str, params: dict[str, Any], state: dict[str, Any], behavior: dict[str, Any]
) -> Any:
    if method == "initialize":
        return {
            "protocolVersion": LATEST_PROTOCOL_VERSION,
            "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
            "serverInfo": {"name": "fake-mcp-server", "version": "1.0.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return _tools_page(state, behavior, params.get("cursor"))
    if method == "tools/call":
        return _handle_tools_call(params, state, behavior)
    if method == "resources/list":
        return {"resources": behavior.get("resources", [])}
    if method == "resources/templates/list":
        return {"resourceTemplates": behavior.get("resourceTemplates", [])}
    if method == "resources/read":
        return _handle_read_resource(params, behavior)
    if method == "prompts/list":
        return {"prompts": behavior.get("prompts", [])}
    if method == "prompts/get":
        return _handle_get_prompt(params, behavior)
    raise JsonRpcError({"code": -32601, "message": f"Method not found: {method}"})


def main() -> None:
    behavior = _load_behavior()
    state: dict[str, Any] = {
        "tools": [dict(item) for item in behavior.get("tools", [])],
        "groups": [dict(item) for item in behavior.get("groups", [])],
    }
    _log(
        {
            "argv": list(sys.argv),
            "cwd": os.getcwd(),
            "env": {
                key: value
                for key, value in os.environ.items()
                if key.startswith("UNITY_MCP_")
                or key.startswith("FAKE_")
                or key == "FAKE_CONFIG_VAR"
            },
        }
    )
    initialize_delay = float(behavior.get("initializeDelay") or 0)
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            request = json.loads(line.decode("utf-8"))
        except json.JSONDecodeError:
            continue
        if "id" not in request:
            continue  # notification
        method = request.get("method", "")
        params = request.get("params") or {}
        if initialize_delay and method == "initialize":
            time.sleep(initialize_delay)
            initialize_delay = 0
        try:
            result = _dispatch(method, params, state, behavior)
            response: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": request["id"],
                "result": result,
            }
        except JsonRpcError as exc:
            response = {"jsonrpc": "2.0", "id": request["id"], "error": exc.value}
        sys.stdout.buffer.write((json.dumps(response) + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
