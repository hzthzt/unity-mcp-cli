from __future__ import annotations

import json
import socket
import struct
from pathlib import Path

import pytest
from fakes import ThreadedTcpServer, recv_exact

from unity_mcp_cli.discovery import (
    UnityInstance,
    discover_instances,
    probe_unity_bridge,
    select_instance,
    wait_for_ready,
)
from unity_mcp_cli.errors import InstanceError, OperationTimeout


def _framed_pong(connection: socket.socket) -> None:
    connection.sendall(b"FRAMING=1\n")
    header = recv_exact(connection, 8)
    length = struct.unpack(">Q", header)[0]
    payload = recv_exact(connection, length)
    if payload != b"ping":
        return
    body = b'{"message":"pong"}'
    connection.sendall(struct.pack(">Q", len(body)) + body)


def _framed_not_pong(connection: socket.socket) -> None:
    connection.sendall(b"FRAMING=1\n")
    header = recv_exact(connection, 8)
    length = struct.unpack(">Q", header)[0]
    recv_exact(connection, length)
    body = b'{"message":"nope"}'
    connection.sendall(struct.pack(">Q", len(body)) + body)


def _framed_oversized_length(connection: socket.socket) -> None:
    connection.sendall(b"FRAMING=1\n")
    header = recv_exact(connection, 8)
    length = struct.unpack(">Q", header)[0]
    recv_exact(connection, length)
    connection.sendall(struct.pack(">Q", 10_001) + b"x" * 8)


def _unframed_pong(connection: socket.socket) -> None:
    # The client reads a handshake line before sending anything, so the
    # unframed server must emit a line first.
    connection.sendall(b"READY\n")
    request = recv_exact(connection, 4)
    if request != b"ping":
        return
    connection.sendall(b'{"message":"pong"}')


def _close_immediately(connection: socket.socket) -> None:
    connection.close()


def _unused_port() -> int:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = int(probe.getsockname()[1])
    probe.close()
    return port


def test_probe_framed_ping_pong():
    server = ThreadedTcpServer(_framed_pong).start()
    try:
        assert probe_unity_bridge(server.port, timeout=2.0) is True
    finally:
        server.close()


def test_probe_unframed_ping_pong():
    server = ThreadedTcpServer(_unframed_pong).start()
    try:
        assert probe_unity_bridge(server.port, timeout=2.0) is True
    finally:
        server.close()


def test_probe_wrong_payload_rejected():
    server = ThreadedTcpServer(_framed_not_pong).start()
    try:
        assert probe_unity_bridge(server.port, timeout=2.0) is False
    finally:
        server.close()


def test_probe_oversized_frame_rejected():
    server = ThreadedTcpServer(_framed_oversized_length).start()
    try:
        assert probe_unity_bridge(server.port, timeout=2.0) is False
    finally:
        server.close()


def test_probe_closed_connection_rejected():
    server = ThreadedTcpServer(_close_immediately).start()
    try:
        assert probe_unity_bridge(server.port, timeout=2.0) is False
    finally:
        server.close()


def test_probe_connection_refused():
    assert probe_unity_bridge(_unused_port(), timeout=0.5) is False


def test_probe_invalid_port():
    assert probe_unity_bridge(0, timeout=0.1) is False
    assert probe_unity_bridge(65536, timeout=0.1) is False


def _write_status(registry: Path, instance_hash: str, **fields) -> None:
    value = {
        "project_path": str(registry / "Project"),
        "project_name": "Project",
        "unity_port": 9000,
        "reloading": False,
        "last_heartbeat": "2026-01-01T00:00:00+00:00",
        "unity_version": "2022.3.0f1",
    }
    value.update(fields)
    (registry / f"unity-mcp-status-{instance_hash}.json").write_text(
        json.dumps(value), encoding="utf-8"
    )


def _always_probe(port: int, timeout: float) -> bool:
    return True


def test_discover_instances_parses_registry(tmp_path):
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "Project").mkdir()
    _write_status(
        registry,
        "abc123",
        project_path=str(registry / "Project"),
        project_name="Game",
        unity_port=9101,
        reloading=True,
        reason="domain reload",
    )
    instances = discover_instances(registry, probe=_always_probe)
    assert len(instances) == 1
    instance = instances[0]
    assert instance.id == "Game@abc123"
    assert instance.name == "Game"
    assert instance.hash == "abc123"
    assert instance.port == 9101
    assert instance.status == "reloading"
    assert instance.reason == "domain reload"
    assert instance.unity_version == "2022.3.0f1"
    assert instance.registry_file == str(registry / "unity-mcp-status-abc123.json")


def test_discover_instances_normalizes_assets_project_path(tmp_path):
    registry = tmp_path / "registry"
    project = registry / "Project"
    (project / "Assets").mkdir(parents=True)
    _write_status(
        registry,
        "abc",
        project_path=str(project / "Assets"),
    )
    instances = discover_instances(registry, probe=_always_probe)
    assert len(instances) == 1
    assert Path(instances[0].path) == project.resolve()
    assert instances[0].name == "Project"


def test_discover_instances_filters_unreachable_and_missing(tmp_path):
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "Project").mkdir()
    _write_status(registry, "reachable", unity_port=9101)
    _write_status(registry, "unreachable", unity_port=9202)
    (registry / "unity-mcp-status-nodir.json").write_text(
        json.dumps({"project_path": str(tmp_path / "missing-dir"), "unity_port": 9101}),
        encoding="utf-8",
    )

    def probe(port: int, timeout: float) -> bool:
        return port == 9101

    instances = discover_instances(registry, probe=probe)
    assert [item.hash for item in instances] == ["reachable"]


def test_discover_instances_ignores_bad_files(tmp_path):
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "Project").mkdir()
    (registry / "unity-mcp-status-bad.json").write_text("{not json", encoding="utf-8")
    (registry / "unity-mcp-status-array.json").write_text("[1]", encoding="utf-8")
    (registry / "unity-mcp-status-notool.json").write_text(
        json.dumps({"project_path": str(registry / "Project")}), encoding="utf-8"
    )
    (registry / "unity-mcp-port-abc.json").write_text(json.dumps({"unity_port": 9101}))
    assert discover_instances(registry, probe=_always_probe) == []


def test_discover_instances_dedupes_and_orders_by_freshness(tmp_path):
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "Project").mkdir()
    _write_status(
        registry,
        "older",
        project_path=str(registry / "Project"),
        project_name="Game",
        unity_port=9101,
        last_heartbeat="2026-01-01T00:00:00+00:00",
    )
    _write_status(
        registry,
        "newer",
        project_path=str(registry / "Project"),
        project_name="Game",
        unity_port=9101,
        last_heartbeat="2026-01-01T00:00:02+00:00",
    )
    _write_status(
        registry,
        "second",
        project_path=str(registry / "Project"),
        project_name="Other",
        unity_port=9303,
        last_heartbeat="2026-01-01T00:00:01+00:00",
    )
    instances = discover_instances(registry, probe=_always_probe)
    assert [item.hash for item in instances] == ["newer", "second"]
    assert [item.port for item in instances] == [9101, 9303]


def _instance(
    project_name: str,
    instance_hash: str,
    port: int,
    *,
    path: str | None = None,
    status: str = "ready",
) -> UnityInstance:
    return UnityInstance(
        id=f"{project_name}@{instance_hash}",
        name=project_name,
        path=path or f"C:/unity/{project_name}",
        hash=instance_hash,
        port=port,
        status=status,
        reason=status,
        last_heartbeat=None,
        unity_version=None,
        registry_file="registry.json",
    )


def test_select_instance_single():
    instance = _instance("Game", "abc", 9001)
    assert select_instance([instance]).id == "Game@abc"


def test_select_instance_by_id_and_hash():
    first = _instance("Game", "abc", 9001)
    second = _instance("Editor", "def", 9002)
    assert select_instance([first, second], instance="Game@abc") == first
    assert select_instance([first, second], instance="def") == second


def test_select_instance_by_project(tmp_path):
    project = tmp_path / "Project"
    project.mkdir()
    instance = _instance("Project", "abc", 9001, path=str(project))
    selected = select_instance([instance], project=project)
    assert selected == instance


def test_select_instance_project_case_insensitive(tmp_path):
    project = tmp_path / "MyProject"
    project.mkdir()
    instance = _instance("Project", "abc", 9001, path=str(project))
    assert select_instance([instance], project=tmp_path / "myproject") == instance


def test_select_instance_errors():
    first = _instance("Game", "abc", 9001)
    second = _instance("Editor", "def", 9002)
    with pytest.raises(InstanceError, match="No ready Unity instance matches project"):
        select_instance([first, second], project=Path("C:/nope"))
    with pytest.raises(InstanceError, match="was not found or is not ready"):
        select_instance([first, second], instance="missing")
    with pytest.raises(InstanceError, match="No ready Unity Editor instances were discovered"):
        select_instance([])
    with pytest.raises(InstanceError, match="Multiple Unity Editor instances are ready"):
        select_instance([first, second])


def test_select_instance_ambiguous_hash():
    first = _instance("Game", "shared", 9001)
    second = _instance("Editor", "shared", 9002)
    with pytest.raises(InstanceError, match="ambiguous"):
        select_instance([first, second], instance="shared")


def test_wait_for_ready_succeeds_when_status_flips(monkeypatch, tmp_path):
    reloading = _instance("Game", "abc", 9001, status="reloading")
    ready = _instance("Game", "abc", 9001, status="ready")
    calls = {"count": 0}

    def fake_discover(registry_dir):
        calls["count"] += 1
        return [reloading if calls["count"] == 1 else ready]

    monkeypatch.setattr("unity_mcp_cli.discovery.discover_instances", fake_discover)
    selected = wait_for_ready(tmp_path, instance=None, project=None, timeout=2.0, interval=0.01)
    assert selected.status == "ready"
    assert calls["count"] == 2


def test_wait_for_ready_times_out(monkeypatch, tmp_path):
    reloading = _instance("Game", "abc", 9001, status="reloading")
    monkeypatch.setattr(
        "unity_mcp_cli.discovery.discover_instances", lambda registry_dir: [reloading]
    )
    with pytest.raises(OperationTimeout, match="is reloading"):
        wait_for_ready(tmp_path, instance=None, project=None, timeout=0.15, interval=0.01)


def test_wait_for_ready_ambiguity_propagates_immediately(monkeypatch, tmp_path):
    first = _instance("Game", "abc", 9001)
    second = _instance("Editor", "def", 9002)
    monkeypatch.setattr(
        "unity_mcp_cli.discovery.discover_instances", lambda registry_dir: [first, second]
    )
    with pytest.raises(InstanceError, match="Multiple Unity Editor instances are ready"):
        wait_for_ready(tmp_path, instance=None, project=None, timeout=2.0, interval=0.01)


def test_wait_for_ready_accepts_initial_ready(monkeypatch, tmp_path):
    ready = _instance("Game", "abc", 9001, status="ready")
    monkeypatch.setattr("unity_mcp_cli.discovery.discover_instances", lambda registry_dir: [ready])
    selected = wait_for_ready(tmp_path, instance=None, project=None, timeout=2.0, interval=0.01)
    assert selected == ready
