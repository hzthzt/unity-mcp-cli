"""Shared helpers for unity-mcp-cli tests (not collected as tests)."""

from __future__ import annotations

import socket
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from unity_mcp_cli.config import AppConfig, ServerConfig


class ThreadedTcpServer:
    """Runs a blocking socket handler in background threads (for sync tests)."""

    def __init__(self, handler: Callable[[socket.socket], None]) -> None:
        self.handler = handler
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(8)
        self.port = int(self._listener.getsockname()[1])
        self._acceptor = threading.Thread(target=self._accept_loop, daemon=True)

    def start(self) -> ThreadedTcpServer:
        self._acceptor.start()
        return self

    def _accept_loop(self) -> None:
        while True:
            try:
                connection, _ = self._listener.accept()
            except OSError:
                return
            worker = threading.Thread(target=self._safe_handle, args=(connection,), daemon=True)
            worker.start()

    def _safe_handle(self, connection: socket.socket) -> None:
        try:
            with connection:
                self.handler(connection)
        except OSError:
            pass

    def close(self) -> None:
        try:
            self._listener.close()
        except OSError:
            pass


def recv_exact(connection: socket.socket, count: int) -> bytes:
    data = bytearray()
    while len(data) < count:
        chunk = connection.recv(count - len(data))
        if not chunk:
            raise OSError("Connection closed while receiving")
        data.extend(chunk)
    return bytes(data)


def recv_line(connection: socket.socket, limit: int = 1 << 20) -> bytes:
    data = bytearray()
    while not data.endswith(b"\n"):
        if len(data) >= limit:
            break
        chunk = connection.recv(4096)
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


class FakeSession:
    """Duck-typed McpSession used to drive command/batch logic without MCP."""

    def __init__(self) -> None:
        self.tools: list[dict[str, Any]] = []
        self.resources: list[dict[str, Any]] = []
        self.templates: list[dict[str, Any]] = []
        self.prompts: list[dict[str, Any]] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.reads: list[str] = []
        self.prompt_gets: list[tuple[str, dict[str, Any] | None]] = []

    async def list_tools(self, *, include_hidden: bool = True) -> list[dict[str, Any]]:
        return self.tools

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        self.calls.append((name, dict(arguments or {})))
        return {"ok": name, "arguments": dict(arguments or {})}

    async def list_resources(self) -> list[dict[str, Any]]:
        return self.resources

    async def list_resource_templates(self) -> list[dict[str, Any]]:
        return self.templates

    async def read_resource(self, uri: str) -> Any:
        self.reads.append(uri)
        return {"uri": uri}

    async def list_prompts(self) -> list[dict[str, Any]]:
        return self.prompts

    async def get_prompt(self, name: str, arguments: dict[str, str] | None = None) -> Any:
        self.prompt_gets.append((name, arguments))
        return {"name": name, "arguments": arguments}


def make_config(tmp_path: Path, **server: Any) -> AppConfig:
    """Build an AppConfig with a synthetic server configuration."""

    return AppConfig(
        profile="default",
        server=ServerConfig(**server),
        project=None,
        instance=None,
        registry_dir=tmp_path / "registry",
        timeout=5.0,
    )
