from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fakes import make_config

import unity_mcp_cli.cli as cli
from unity_mcp_cli.errors import BatchError, ConfigError, UnityToolError


def test_parse_batch_entry_valid():
    assert cli._parse_batch_entry({"command": "scene.load", "arguments": {"path": "x"}}, 0) == (
        "scene.load",
        {"path": "x"},
    )
    assert cli._parse_batch_entry({"id": "echo", "args": {"a": 1}}, 3) == ("echo", {"a": 1})
    assert cli._parse_batch_entry({"command": "echo"}, 1) == ("echo", {})


@pytest.mark.parametrize(
    "value,match",
    [
        ("not-an-object", "must be an object"),
        ({"arguments": {}}, "missing a command id"),
        ({"command": ""}, "missing a command id"),
        ({"command": "echo", "arguments": "nope"}, "arguments must be an object"),
    ],
)
def test_parse_batch_entry_invalid(value, match):
    with pytest.raises(ConfigError, match=match):
        cli._parse_batch_entry(value, 0)


def _run_batch_fixture(
    tmp_path,
    monkeypatch,
    *,
    script=None,
    fail_at: str | None = "boom",
    client_required_editor: list[bool] | None = None,
):
    calls: list[str] = []

    async def fake_invoke(client, command_id, arguments, *, verify=False):
        calls.append(command_id)
        if fail_at and command_id == fail_at:
            raise UnityToolError(f"step failed: {command_id}")
        return {"ok": command_id}

    captured_required: list[bool] = []

    @asynccontextmanager
    async def fake_open_client(namespace, config, *, required_editor=False):
        captured_required.append(required_editor)
        yield "fake-client"

    monkeypatch.setattr(cli, "invoke_command", fake_invoke)
    monkeypatch.setattr(cli, "_open_client", fake_open_client)
    return calls, captured_required


@pytest.mark.asyncio
async def test_batch_runs_in_order_and_stops_on_failure(tmp_path, monkeypatch):
    calls, _ = _run_batch_fixture(tmp_path, monkeypatch)
    batch = tmp_path / "batch.json"
    batch.write_text(
        json.dumps(
            [
                {"command": "scene.hierarchy", "arguments": {}},
                {"command": "boom"},
                {"command": "scene.save"},
            ]
        ),
        encoding="utf-8",
    )
    namespace = SimpleNamespace(file=batch, dry_run=False, verify=False)
    with pytest.raises(BatchError, match="One or more batch steps failed") as exc:
        await cli._run_batch(namespace, make_config(tmp_path))
    assert calls == ["scene.hierarchy", "boom"]
    steps = exc.value.details
    assert [step["index"] for step in steps] == [0, 1]
    assert [step["command"] for step in steps] == ["scene.hierarchy", "boom"]
    assert steps[0]["success"] is True
    assert steps[0]["result"] == {"ok": "scene.hierarchy"}
    assert steps[1]["success"] is False
    assert steps[1]["error"]["code"] == "unity_tool_error"


@pytest.mark.asyncio
async def test_batch_continue_on_error_runs_everything(tmp_path, monkeypatch):
    calls, _ = _run_batch_fixture(tmp_path, monkeypatch)
    batch = tmp_path / "batch.json"
    batch.write_text(
        json.dumps(
            {
                "continueOnError": True,
                "commands": [
                    {"command": "editor.play"},
                    {"command": "boom"},
                    {"command": "editor.stop"},
                ],
            }
        ),
        encoding="utf-8",
    )
    namespace = SimpleNamespace(file=batch, dry_run=False, verify=False)
    with pytest.raises(BatchError) as exc:
        await cli._run_batch(namespace, make_config(tmp_path))
    assert calls == ["editor.play", "boom", "editor.stop"]
    assert [step["success"] for step in exc.value.details] == [True, False, True]


@pytest.mark.asyncio
async def test_batch_all_success_returns_aggregate(tmp_path, monkeypatch):
    calls, _ = _run_batch_fixture(tmp_path, monkeypatch, fail_at=None)
    batch = tmp_path / "batch.json"
    batch.write_text(
        json.dumps([{"command": "scene.hierarchy"}, {"command": "scene.save"}]),
        encoding="utf-8",
    )
    namespace = SimpleNamespace(file=batch, dry_run=False, verify=False)
    result = await cli._run_batch(namespace, make_config(tmp_path))
    assert calls == ["scene.hierarchy", "scene.save"]
    assert result["success"] is True
    assert [step["index"] for step in result["steps"]] == [0, 1]


@pytest.mark.asyncio
async def test_batch_dry_run_plans_without_client(tmp_path, monkeypatch):
    calls, captured = _run_batch_fixture(tmp_path, monkeypatch, fail_at=None)
    batch = tmp_path / "batch.json"
    batch.write_text(
        json.dumps([{"command": "scene.load", "arguments": {"path": "x"}}]),
        encoding="utf-8",
    )
    namespace = SimpleNamespace(file=batch, dry_run=True, verify=False)
    result = await cli._run_batch(namespace, make_config(tmp_path))
    assert result == {
        "dryRun": True,
        "steps": [
            {
                "command": "scene.load",
                "tool": "manage_scene",
                "arguments": {"action": "load", "path": "x"},
                "source": "adapter",
                "sideEffects": "write",
            }
        ],
    }
    assert calls == []
    assert captured == []


@pytest.mark.asyncio
async def test_batch_requires_editor_when_write_adapter_present(tmp_path, monkeypatch):
    _, captured = _run_batch_fixture(tmp_path, monkeypatch, fail_at=None)
    batch = tmp_path / "batch.json"
    batch.write_text(json.dumps([{"command": "scene.save"}]), encoding="utf-8")
    namespace = SimpleNamespace(file=batch, dry_run=False, verify=False)
    await cli._run_batch(namespace, make_config(tmp_path))
    assert captured == [True]


@pytest.mark.asyncio
async def test_batch_dynamic_tool_does_not_require_editor(tmp_path, monkeypatch):
    """All stable adapters require an Editor; only dynamic MCP tools do not."""

    _, captured = _run_batch_fixture(tmp_path, monkeypatch, fail_at=None)
    batch = tmp_path / "batch.json"
    batch.write_text(json.dumps([{"command": "some_mcp_tool"}]), encoding="utf-8")
    namespace = SimpleNamespace(file=batch, dry_run=False, verify=False)
    await cli._run_batch(namespace, make_config(tmp_path))
    assert captured == [False]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content,match",
    [
        ({"commands": "nope"}, "must be an array or an object"),
        ([{"arguments": {}}], "missing a command id"),
        ("not-json", "Cannot read JSON file"),
    ],
)
async def test_batch_invalid_files(tmp_path, monkeypatch, content, match):
    _, _ = _run_batch_fixture(tmp_path, monkeypatch)
    batch = tmp_path / "batch.json"
    if content == "not-json":
        batch.write_text("not-json", encoding="utf-8")
    else:
        batch.write_text(json.dumps(content), encoding="utf-8")
    namespace = SimpleNamespace(file=batch, dry_run=False, verify=False)
    with pytest.raises(ConfigError, match=match):
        await cli._run_batch(namespace, make_config(tmp_path))
