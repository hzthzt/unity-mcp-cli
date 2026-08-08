from __future__ import annotations

import asyncio
import json
import socket
import sys
from pathlib import Path

import pytest

import unity_mcp_cli.persistent as persistent
from unity_mcp_cli.config import AppConfig, ServerConfig
from unity_mcp_cli.errors import (
    BatchError,
    ConfigError,
    InstanceError,
    McpError,
    OperationTimeout,
    UnityToolError,
)
from unity_mcp_cli.persistent import (
    PersistentSessionClient,
    _config_from_dict,
    _config_to_dict,
    _daemon_command,
    _raise_remote_error,
    _validate_name,
    list_persistent_sessions,
    stop_persistent_session,
)

FAKE_MCP_SERVER = str(Path(__file__).resolve().parent / "fake_mcp_server.py")


def _config(tmp_path: Path, *, timeout: float = 10.0) -> AppConfig:
    behavior = tmp_path / "behavior.json"
    behavior.write_text(
        json.dumps(
            {
                "tools": [{"name": "echo", "inputSchema": {"type": "object"}}],
                "callTool": {
                    "echo": {
                        "content": [{"type": "text", "text": "ignored"}],
                        "structuredContent": {"echoed": True},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    return AppConfig(
        profile="default",
        server=ServerConfig(
            executable=sys.executable,
            args=(FAKE_MCP_SERVER,),
            env={"FAKE_MCP_BEHAVIOR": str(behavior)},
        ),
        project=None,
        instance=None,
        registry_dir=tmp_path / "registry",
        timeout=timeout,
    )


@pytest.mark.parametrize("name", ["alpha", "alpha-beta_1.2", "a" * 64])
def test_validate_name_accepts(name):
    _validate_name(name)


@pytest.mark.parametrize("name", ["", "bad name", "bad/name", "bad\\name", "日本語"])
def test_validate_name_rejects(name):
    with pytest.raises(ConfigError, match="Session names may contain only"):
        _validate_name(name)


def test_daemon_command_uses_module(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert _daemon_command(Path("bootstrap.json")) == [
        sys.executable,
        "-m",
        "unity_mcp_cli",
        "__session-daemon",
        "bootstrap.json",
    ]


def test_daemon_command_frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert _daemon_command(Path("bootstrap.json")) == [
        sys.executable,
        "__session-daemon",
        "bootstrap.json",
    ]


def test_config_round_trip(tmp_path):
    config = AppConfig(
        profile="local",
        server=ServerConfig(
            executable="uvx",
            args=("--from", "pkg", "mcp-for-unity"),
            env={"KEY": "value"},
            cwd=tmp_path,
            python="py3",
            script="server.py",
        ),
        project=tmp_path / "Project",
        instance="Game@abc",
        registry_dir=tmp_path / "registry",
        timeout=7.5,
    )
    data = _config_to_dict(config)
    assert data["server"]["args"] == ["--from", "pkg", "mcp-for-unity"]
    assert data["server"]["cwd"] == str(tmp_path)
    restored = _config_from_dict(data)
    assert restored == config


@pytest.mark.parametrize(
    "exit_code,error_class",
    [
        (1, ConfigError),
        (2, InstanceError),
        (3, McpError),
        (4, UnityToolError),
        (5, OperationTimeout),
        (6, BatchError),
        (99, McpError),
    ],
)
def test_raise_remote_error_maps_exit_codes(exit_code, error_class):
    response = {
        "exitCode": exit_code,
        "error": {"code": "some_code", "message": "remote message", "details": {"a": 1}},
    }
    with pytest.raises(error_class) as exc:
        _raise_remote_error(response)
    assert exc.value.message == "remote message"
    assert exc.value.details == {"a": 1}


async def _start_fake_session_server(requests: list[dict], *, responder=None):
    async def handler(reader, writer):
        raw = await reader.readline()
        if not raw:
            writer.close()
            return
        request = json.loads(raw)
        requests.append(request)
        if responder is not None:
            response = responder(request)
        else:
            result = _default_result(request)
            response = {"success": True, "result": result}
        writer.write((json.dumps(response) + "\n").encode("utf-8"))
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    return server, port


def _default_result(request):
    action = request.get("action")
    if action == "ping":
        return {"pid": 123, "ready": True}
    if action == "stop":
        return {"stopped": True, "pid": 123}
    return {"handled": action, "payload": request.get("payload")}


@pytest.mark.asyncio
async def test_persistent_client_protocol_actions(tmp_path, monkeypatch):
    requests: list[dict] = []
    server, port = await _start_fake_session_server(requests)
    metadata = tmp_path / "s.json"
    metadata.write_text(json.dumps({"port": port, "token": "tok-1"}), encoding="utf-8")
    monkeypatch.setattr(persistent, "_metadata_path", lambda name: metadata)
    try:
        client = PersistentSessionClient("s", timeout=2.0)
        assert await client.ping() == {"pid": 123, "ready": True}
        assert await client.list_tools() == {
            "handled": "list_tools",
            "payload": {"includeHidden": True},
        }
        result = await client.call_tool("echo", {"x": 1})
        assert result["payload"] == {"name": "echo", "arguments": {"x": 1}}
        assert await client.list_resources() == {"handled": "list_resources", "payload": {}}
        assert await client.list_resource_templates() == {
            "handled": "list_resource_templates",
            "payload": {},
        }
        await client.read_resource("test://a")
        await client.list_prompts()
        await client.get_prompt("greet", {"name": "x"})
        await client.stop()
    finally:
        server.close()
        await server.wait_closed()
    actions = [item["action"] for item in requests]
    assert actions == [
        "ping",
        "list_tools",
        "call_tool",
        "list_resources",
        "list_resource_templates",
        "read_resource",
        "list_prompts",
        "get_prompt",
        "stop",
    ]
    assert requests[0] == {"token": "tok-1", "action": "ping", "payload": {}}
    assert requests[2] == {
        "token": "tok-1",
        "action": "call_tool",
        "payload": {"name": "echo", "arguments": {"x": 1}},
    }


@pytest.mark.asyncio
async def test_persistent_client_remote_error(tmp_path, monkeypatch):
    def responder(request):
        return {
            "success": False,
            "exitCode": 4,
            "error": {"code": "unity_tool_error", "message": "remote boom", "details": [1]},
        }

    server, port = await _start_fake_session_server([], responder=responder)
    metadata = tmp_path / "s.json"
    metadata.write_text(json.dumps({"port": port, "token": "tok"}), encoding="utf-8")
    monkeypatch.setattr(persistent, "_metadata_path", lambda name: metadata)
    try:
        client = PersistentSessionClient("s", timeout=2.0)
        with pytest.raises(UnityToolError, match="remote boom") as exc:
            await client.ping()
        assert exc.value.details == [1]
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_persistent_client_connection_refused(tmp_path, monkeypatch):
    async def refused(*args, **kwargs):
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(asyncio, "open_connection", refused)
    metadata = tmp_path / "s.json"
    metadata.write_text(json.dumps({"port": 9001, "token": "tok"}), encoding="utf-8")
    monkeypatch.setattr(persistent, "_metadata_path", lambda name: metadata)
    client = PersistentSessionClient("s", timeout=0.5)
    with pytest.raises(McpError, match="is not running"):
        await client.ping()


@pytest.mark.asyncio
async def test_persistent_client_timeout(tmp_path, monkeypatch):
    async def silent_handler(reader, writer):
        await reader.readline()
        await asyncio.sleep(10)

    server = await asyncio.start_server(silent_handler, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    metadata = tmp_path / "s.json"
    metadata.write_text(json.dumps({"port": port, "token": "tok"}), encoding="utf-8")
    monkeypatch.setattr(persistent, "_metadata_path", lambda name: metadata)
    try:
        client = PersistentSessionClient("s", timeout=0.3)
        with pytest.raises(OperationTimeout, match="did not respond"):
            await client.ping()
    finally:
        server.close()
        await server.wait_closed()


def test_persistent_client_missing_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(persistent, "_metadata_path", lambda name: tmp_path / "missing.json")
    with pytest.raises(McpError, match="does not exist"):
        PersistentSessionClient("s", timeout=1.0)


def test_persistent_client_invalid_name(tmp_path):
    with pytest.raises(ConfigError):
        PersistentSessionClient("bad name", timeout=1.0)


@pytest.mark.asyncio
async def test_list_persistent_sessions_running_and_stale(tmp_path, monkeypatch):
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    monkeypatch.setattr(persistent, "_session_dir", lambda: session_dir)

    requests: list[dict] = []
    server, port = await _start_fake_session_server(requests)
    try:
        stale_listener = socket.socket()
        stale_listener.bind(("127.0.0.1", 0))
        stale_port = int(stale_listener.getsockname()[1])
        stale_listener.close()
        (session_dir / "active.json").write_text(
            json.dumps({"name": "active", "port": port, "token": "tok"}), encoding="utf-8"
        )
        (session_dir / "stale.json").write_text(
            json.dumps({"name": "stale", "port": stale_port, "token": "tok"}),
            encoding="utf-8",
        )
        sessions = await list_persistent_sessions(timeout=0.5)
        by_name = {item["name"]: item for item in sessions}
        assert by_name["active"]["state"] == "running"
        assert by_name["active"]["ready"] is True
        assert by_name["stale"]["state"] == "stale"
        assert "error" in by_name["stale"]
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_run_daemon_end_to_end(tmp_path, monkeypatch):
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    monkeypatch.setattr(persistent, "_session_dir", lambda: session_dir)

    config = _config(tmp_path)
    bootstrap_path = tmp_path / "work.bootstrap.json"
    bootstrap_path.write_text(
        json.dumps(
            {
                "name": "work",
                "token": "secret-token",
                "instanceId": "Game@abc",
                "config": _config_to_dict(config),
            }
        ),
        encoding="utf-8",
    )
    task = asyncio.create_task(persistent.run_daemon(bootstrap_path))
    metadata_path = session_dir / "work.json"
    try:
        for _ in range(200):
            if metadata_path.exists():
                break
            await asyncio.sleep(0.05)
        assert metadata_path.exists()
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        assert metadata["name"] == "work"
        assert metadata["token"] == "secret-token"
        assert metadata["instance"] == "Game@abc"

        client = PersistentSessionClient("work", timeout=5.0)
        assert (await client.ping())["ready"] is True
        tools = await client.list_tools()
        assert any(item["id"] == "echo" for item in tools)
        assert await client.call_tool("echo", {"x": 1}) == {"echoed": True}
        stopped = await stop_persistent_session("work", timeout=5.0)
        assert stopped["stopped"] is True
        await asyncio.wait_for(task, timeout=10.0)
        assert not metadata_path.exists()
        assert not bootstrap_path.exists()
    finally:
        if not task.done():
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_run_daemon_rejects_bad_token(tmp_path, monkeypatch):
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    monkeypatch.setattr(persistent, "_session_dir", lambda: session_dir)

    config = _config(tmp_path)
    bootstrap_path = tmp_path / "work.bootstrap.json"
    bootstrap_path.write_text(
        json.dumps(
            {
                "name": "work",
                "token": "real-token",
                "instanceId": None,
                "config": _config_to_dict(config),
            }
        ),
        encoding="utf-8",
    )
    task = asyncio.create_task(persistent.run_daemon(bootstrap_path))
    metadata_path = session_dir / "work.json"
    try:
        for _ in range(200):
            if metadata_path.exists():
                break
            await asyncio.sleep(0.05)
        assert metadata_path.exists()
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        reader, writer = await asyncio.open_connection("127.0.0.1", metadata["port"])
        writer.write(
            (json.dumps({"token": "wrong-token", "action": "ping", "payload": {}}) + "\n").encode(
                "utf-8"
            )
        )
        await writer.drain()
        raw = await asyncio.wait_for(reader.readline(), timeout=5.0)
        writer.close()
        await writer.wait_closed()
        response = json.loads(raw)
        assert response["success"] is False
        assert response["exitCode"] == 1
        assert "Invalid persistent session token" in response["error"]["message"]
    finally:
        if not task.done():
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
