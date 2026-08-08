from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import subprocess
import sys
import time
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any

from platformdirs import user_runtime_path

from .config import AppConfig, ServerConfig
from .errors import (
    BatchError,
    CliError,
    ConfigError,
    InstanceError,
    McpError,
    OperationTimeout,
    UnityToolError,
)
from .session import McpSession

SESSION_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


class PersistentSessionClient:
    def __init__(self, name: str, timeout: float = 30.0) -> None:
        _validate_name(name)
        self.name = name
        self.timeout = timeout
        self.metadata = _read_metadata(name)

    async def __aenter__(self) -> PersistentSessionClient:
        await self.ping()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        return None

    async def ping(self) -> dict[str, Any]:
        return await self._request("ping")

    async def list_tools(self, *, include_hidden: bool = True) -> list[dict[str, Any]]:
        return await self._request("list_tools", {"includeHidden": include_hidden})

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        return await self._request("call_tool", {"name": name, "arguments": arguments or {}})

    async def list_resources(self) -> list[dict[str, Any]]:
        return await self._request("list_resources")

    async def list_resource_templates(self) -> list[dict[str, Any]]:
        return await self._request("list_resource_templates")

    async def read_resource(self, uri: str) -> Any:
        return await self._request("read_resource", {"uri": uri})

    async def list_prompts(self) -> list[dict[str, Any]]:
        return await self._request("list_prompts")

    async def get_prompt(self, name: str, arguments: dict[str, str] | None = None) -> Any:
        return await self._request("get_prompt", {"name": name, "arguments": arguments})

    async def stop(self) -> dict[str, Any]:
        return await self._request("stop")

    async def _request(self, action: str, payload: dict[str, Any] | None = None) -> Any:
        request = {
            "token": self.metadata["token"],
            "action": action,
            "payload": payload or {},
        }
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", int(self.metadata["port"])),
                timeout=self.timeout,
            )
            writer.write(json.dumps(request, separators=(",", ":")).encode("utf-8") + b"\n")
            await writer.drain()
            raw = await asyncio.wait_for(reader.readline(), timeout=self.timeout)
            writer.close()
            await writer.wait_closed()
        except TimeoutError as exc:
            raise OperationTimeout(f"Persistent session '{self.name}' did not respond") from exc
        except OSError as exc:
            raise McpError(f"Persistent session '{self.name}' is not running: {exc}") from exc
        if not raw:
            raise McpError(f"Persistent session '{self.name}' closed without a response")
        response = json.loads(raw)
        if response.get("success"):
            return response.get("result")
        _raise_remote_error(response)
        raise AssertionError("unreachable")


async def start_persistent_session(
    name: str,
    config: AppConfig,
    *,
    instance_id: str | None,
) -> dict[str, Any]:
    _validate_name(name)
    try:
        existing = PersistentSessionClient(name, min(config.timeout, 2.0))
        await existing.ping()
    except (CliError, OSError, KeyError, json.JSONDecodeError):
        pass
    else:
        raise ConfigError(f"Persistent session '{name}' is already running")

    directory = _session_dir()
    bootstrap_path = directory / f"{name}.bootstrap.json"
    log_path = directory / f"{name}.log"
    bootstrap = {
        "name": name,
        "token": secrets.token_urlsafe(32),
        "instanceId": instance_id,
        "config": _config_to_dict(config),
    }
    bootstrap_path.write_text(json.dumps(bootstrap, indent=2), encoding="utf-8")
    _restrict_file(bootstrap_path)
    command = _daemon_command(bootstrap_path)
    log_handle = log_path.open("ab")
    process_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": log_handle,
        "stderr": subprocess.STDOUT,
        "cwd": str(Path.cwd()),
        "close_fds": True,
    }
    if getattr(sys, "frozen", False):
        child_environment = os.environ.copy()
        child_environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        process_kwargs["env"] = child_environment
    if os.name == "nt":
        process_kwargs["creationflags"] = (
            subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        )
    else:
        process_kwargs["start_new_session"] = True
    process = subprocess.Popen(command, **process_kwargs)
    log_handle.close()

    deadline = time.monotonic() + config.timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        await asyncio.sleep(0.1)
        try:
            client = PersistentSessionClient(name, min(config.timeout, 1.0))
            result = await client.ping()
            return {**result, "name": name, "log": str(log_path)}
        except (CliError, OSError, KeyError, json.JSONDecodeError) as exc:
            last_error = exc
    message = f"Persistent session '{name}' failed to start"
    if last_error:
        message += f": {last_error}"
    raise McpError(message, details={"log": str(log_path), "pid": process.pid})


async def list_persistent_sessions(timeout: float = 0.5) -> list[dict[str, Any]]:
    sessions: list[dict[str, Any]] = []
    for path in sorted(_session_dir().glob("*.json")):
        if path.name.endswith(".bootstrap.json"):
            continue
        try:
            metadata = json.loads(path.read_text(encoding="utf-8"))
            client = PersistentSessionClient(path.stem, timeout)
            ping = await client.ping()
            public_metadata = {key: value for key, value in metadata.items() if key != "token"}
            sessions.append({**public_metadata, "state": "running", **ping})
        except Exception as exc:
            sessions.append({"name": path.stem, "state": "stale", "error": str(exc)})
    return sessions


async def stop_persistent_session(name: str, timeout: float = 5.0) -> dict[str, Any]:
    client = PersistentSessionClient(name, timeout)
    result = await client.stop()
    deadline = time.monotonic() + timeout
    metadata_path = _metadata_path(name)
    while metadata_path.exists() and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    return result


async def run_daemon(bootstrap_path: Path) -> None:
    bootstrap = json.loads(bootstrap_path.read_text(encoding="utf-8"))
    name = bootstrap["name"]
    token = bootstrap["token"]
    config = _config_from_dict(bootstrap["config"])
    stop_event = asyncio.Event()
    call_lock = asyncio.Lock()
    mcp: McpSession | None = None

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout=config.timeout)
            request = json.loads(raw)
            if not secrets.compare_digest(str(request.get("token", "")), token):
                raise ConfigError("Invalid persistent session token")
            async with call_lock:
                result = await _dispatch_daemon(mcp, request, stop_event)
            response = {"success": True, "result": result}
        except CliError as exc:
            response = {**exc.as_dict(), "exitCode": int(exc.exit_code)}
        except Exception as exc:
            error = McpError(f"Persistent session request failed: {exc}")
            response = {**error.as_dict(), "exitCode": int(error.exit_code)}
        writer.write(json.dumps(response, separators=(",", ":")).encode("utf-8") + b"\n")
        with suppress(Exception):
            await writer.drain()
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    metadata_path = _metadata_path(name)
    try:
        async with McpSession(config, instance_id=bootstrap.get("instanceId")) as active_mcp:
            mcp = active_mcp
            metadata = {
                "name": name,
                "pid": os.getpid(),
                "port": port,
                "token": token,
                "instance": bootstrap.get("instanceId"),
                "profile": config.profile,
                "startedAt": time.time(),
            }
            _atomic_json_write(metadata_path, metadata)
            async with server:
                await stop_event.wait()
    finally:
        server.close()
        await server.wait_closed()
        with suppress(OSError):
            metadata_path.unlink()
        with suppress(OSError):
            bootstrap_path.unlink()


async def _dispatch_daemon(
    mcp: McpSession | None,
    request: dict[str, Any],
    stop_event: asyncio.Event,
) -> Any:
    if mcp is None:
        raise McpError("Persistent MCP session is not ready")
    action = request.get("action")
    payload = request.get("payload") or {}
    if action == "ping":
        return {"pid": os.getpid(), "ready": True}
    if action == "stop":
        stop_event.set()
        return {"stopped": True, "pid": os.getpid()}
    if action == "list_tools":
        return await mcp.list_tools(include_hidden=bool(payload.get("includeHidden", True)))
    if action == "call_tool":
        return await mcp.call_tool(payload["name"], payload.get("arguments"))
    if action == "list_resources":
        return await mcp.list_resources()
    if action == "list_resource_templates":
        return await mcp.list_resource_templates()
    if action == "read_resource":
        return await mcp.read_resource(payload["uri"])
    if action == "list_prompts":
        return await mcp.list_prompts()
    if action == "get_prompt":
        return await mcp.get_prompt(payload["name"], payload.get("arguments"))
    raise ConfigError(f"Unknown persistent session action '{action}'")


def _config_to_dict(config: AppConfig) -> dict[str, Any]:
    server = asdict(config.server)
    server["args"] = list(config.server.args)
    server["cwd"] = str(config.server.cwd) if config.server.cwd else None
    return {
        "profile": config.profile,
        "server": server,
        "project": str(config.project) if config.project else None,
        "instance": config.instance,
        "registryDir": str(config.registry_dir),
        "timeout": config.timeout,
    }


def _config_from_dict(value: dict[str, Any]) -> AppConfig:
    server_value = value["server"]
    server = ServerConfig(
        executable=server_value["executable"],
        args=tuple(server_value["args"]),
        env=dict(server_value["env"]),
        cwd=Path(server_value["cwd"]) if server_value.get("cwd") else None,
        python=server_value.get("python"),
        script=server_value.get("script"),
    )
    return AppConfig(
        profile=value["profile"],
        server=server,
        project=Path(value["project"]) if value.get("project") else None,
        instance=value.get("instance"),
        registry_dir=Path(value["registryDir"]),
        timeout=float(value["timeout"]),
    )


def _raise_remote_error(response: dict[str, Any]) -> None:
    error = response.get("error", {})
    message = str(error.get("message", "Persistent session request failed"))
    details = error.get("details")
    classes: dict[int, type[CliError]] = {
        1: ConfigError,
        2: InstanceError,
        3: McpError,
        4: UnityToolError,
        5: OperationTimeout,
        6: BatchError,
    }
    error_class = classes.get(int(response.get("exitCode", 3)), McpError)
    raise error_class(message, details=details)


def _daemon_command(bootstrap_path: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "__session-daemon", str(bootstrap_path)]
    return [sys.executable, "-m", "unity_mcp_cli", "__session-daemon", str(bootstrap_path)]


def _session_dir() -> Path:
    path = user_runtime_path("unity-mcp-cli", appauthor=False, ensure_exists=True) / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _metadata_path(name: str) -> Path:
    _validate_name(name)
    return _session_dir() / f"{name}.json"


def _read_metadata(name: str) -> dict[str, Any]:
    path = _metadata_path(name)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise McpError(f"Persistent session '{name}' does not exist") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise McpError(f"Cannot read persistent session '{name}': {exc}") from exc
    if not isinstance(value, dict):
        raise McpError(f"Persistent session '{name}' metadata is invalid")
    return value


def _atomic_json_write(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    _restrict_file(temporary)
    temporary.replace(path)


def _restrict_file(path: Path) -> None:
    with suppress(OSError):
        path.chmod(0o600)


def _validate_name(name: str) -> None:
    if not SESSION_NAME.fullmatch(name):
        raise ConfigError("Session names may contain only letters, digits, '.', '_' and '-'")
