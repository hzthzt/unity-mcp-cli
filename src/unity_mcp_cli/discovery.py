from __future__ import annotations

import json
import socket
import struct
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import InstanceError, OperationTimeout

Probe = Callable[[int, float], bool]


@dataclass(frozen=True)
class UnityInstance:
    id: str
    name: str
    path: str
    hash: str
    port: int
    status: str
    reason: str
    last_heartbeat: str | None
    unity_version: str | None
    registry_file: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def probe_unity_bridge(port: int, timeout: float = 0.3) -> bool:
    if not 1 <= port <= 65535:
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as connection:
            connection.settimeout(timeout)
            handshake = bytearray()
            while len(handshake) < 512 and b"\n" not in handshake:
                chunk = connection.recv(256)
                if not chunk:
                    break
                handshake.extend(chunk)
            if b"FRAMING=1" in handshake:
                payload = b"ping"
                connection.sendall(struct.pack(">Q", len(payload)) + payload)
                header = _recv_exact(connection, 8)
                length = struct.unpack(">Q", header)[0]
                if length > 10_000:
                    return False
                return b'"message":"pong"' in _recv_exact(connection, length)
            connection.sendall(b"ping")
            return b'"message":"pong"' in connection.recv(512)
    except (OSError, TimeoutError, ValueError, struct.error):
        return False


def discover_instances(
    registry_dir: Path,
    *,
    probe: Probe = probe_unity_bridge,
    probe_timeout: float = 0.3,
) -> list[UnityInstance]:
    if not registry_dir.is_dir():
        return []
    by_port: dict[int, tuple[float, UnityInstance]] = {}
    for status_file in registry_dir.glob("unity-mcp-status-*.json"):
        data = _read_json(status_file)
        if data is None:
            continue
        instance_hash = status_file.stem.removeprefix("unity-mcp-status-")
        port_data = _read_json(registry_dir / f"unity-mcp-port-{instance_hash}.json") or {}
        port = data.get("unity_port", port_data.get("unity_port"))
        if not isinstance(port, int) or not probe(port, probe_timeout):
            continue
        raw_project_path = str(data.get("project_path") or port_data.get("project_path") or "")
        project_path = _project_root(raw_project_path)
        if not project_path or not Path(project_path).is_dir():
            continue
        project_name = str(data.get("project_name") or Path(project_path).name)
        reloading = bool(data.get("reloading"))
        instance = UnityInstance(
            id=f"{project_name}@{instance_hash}",
            name=project_name,
            path=project_path,
            hash=instance_hash,
            port=port,
            status="reloading" if reloading else "ready",
            reason=str(data.get("reason") or ("reloading" if reloading else "ready")),
            last_heartbeat=_optional_string(data.get("last_heartbeat")),
            unity_version=_optional_string(data.get("unity_version")),
            registry_file=str(status_file),
        )
        freshness = _heartbeat_timestamp(instance.last_heartbeat, status_file.stat().st_mtime)
        previous = by_port.get(port)
        if previous is None or freshness > previous[0]:
            by_port[port] = (freshness, instance)
    return [item[1] for item in sorted(by_port.values(), key=lambda item: item[0], reverse=True)]


def select_instance(
    instances: list[UnityInstance],
    *,
    instance: str | None = None,
    project: Path | None = None,
) -> UnityInstance:
    candidates = instances
    if project is not None:
        wanted = _normalized_path(project)
        candidates = [item for item in candidates if _normalized_path(Path(item.path)) == wanted]
        if not candidates:
            raise InstanceError(f"No ready Unity instance matches project '{project}'")
    if instance:
        exact = [item for item in candidates if item.id == instance]
        if not exact:
            exact = [item for item in candidates if item.hash == instance]
        if not exact:
            raise InstanceError(f"Unity instance '{instance}' was not found or is not ready")
        if len(exact) > 1:
            raise InstanceError(f"Unity instance selector '{instance}' is ambiguous")
        return exact[0]
    if not candidates:
        raise InstanceError("No ready Unity Editor instances were discovered")
    if len(candidates) > 1:
        raise InstanceError(
            "Multiple Unity Editor instances are ready; use --instance or --project",
            details=[item.id for item in candidates],
        )
    return candidates[0]


def wait_for_ready(
    registry_dir: Path,
    *,
    instance: str | None,
    project: Path | None,
    timeout: float,
    interval: float = 0.25,
) -> UnityInstance:
    deadline = time.monotonic() + timeout
    last_error: InstanceError | None = None
    while time.monotonic() < deadline:
        try:
            selected = select_instance(
                discover_instances(registry_dir), instance=instance, project=project
            )
            if selected.status == "ready":
                return selected
            last_error = InstanceError(f"Unity instance '{selected.id}' is {selected.status}")
        except InstanceError as exc:
            last_error = exc
            if "ambiguous" in exc.message or "Multiple" in exc.message:
                raise
            if (instance or project) and not _selector_exists_in_registry(
                registry_dir, instance=instance, project=project
            ):
                raise
        time.sleep(interval)
    detail = last_error.message if last_error else "Unity Editor did not become ready"
    raise OperationTimeout(detail)


def _recv_exact(connection: socket.socket, count: int) -> bytes:
    value = bytearray()
    while len(value) < count:
        chunk = connection.recv(count - len(value))
        if not chunk:
            raise OSError("Connection closed during Unity bridge probe")
        value.extend(chunk)
    return bytes(value)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _project_root(raw_path: str) -> str:
    if not raw_path:
        return ""
    path = Path(raw_path)
    if path.name.casefold() == "assets":
        path = path.parent
    return str(path.resolve())


def _normalized_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").rstrip("/").casefold()


def _heartbeat_timestamp(value: str | None, fallback: float) -> float:
    if value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            pass
    return fallback


def _optional_string(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


def _selector_exists_in_registry(
    registry_dir: Path,
    *,
    instance: str | None,
    project: Path | None,
) -> bool:
    wanted_project = _normalized_path(project) if project else None
    for status_file in registry_dir.glob("unity-mcp-status-*.json"):
        data = _read_json(status_file)
        if data is None:
            continue
        instance_hash = status_file.stem.removeprefix("unity-mcp-status-")
        raw_project_path = str(data.get("project_path") or "")
        project_path = _project_root(raw_project_path)
        project_name = str(data.get("project_name") or Path(project_path).name)
        instance_id = f"{project_name}@{instance_hash}"
        if instance and instance not in {instance_id, instance_hash}:
            continue
        if wanted_project and (
            not project_path or _normalized_path(Path(project_path)) != wanted_project
        ):
            continue
        return True
    return False
