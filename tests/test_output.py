from __future__ import annotations

import io
import json

import pytest

import unity_mcp_cli.cli as cli
from unity_mcp_cli.errors import ConfigError
from unity_mcp_cli.output import write_result


@pytest.mark.parametrize(
    "value",
    [
        {"count": 0, "instances": []},
        [{"index": 0, "success": True}, {"index": 1, "success": False}],
        "plain string",
        42,
        True,
        None,
        {"nested": {"deep": [1, {"x": "y"}]}, "unicode": "中文"},
    ],
)
def test_json_output_is_single_value(value):
    stream = io.StringIO()
    write_result(value, "json", stream=stream)
    output = stream.getvalue()
    assert json.loads(output) == value
    assert output.endswith("\n")


def test_text_output_dict_and_list():
    stream = io.StringIO()
    write_result({"name": "Game", "status": "ready", "items": [{"a": 1}]}, "text", stream=stream)
    lines = stream.getvalue().splitlines()
    assert lines[0] == "name: Game"
    assert lines[1] == "status: ready"
    assert lines[2] == "items:"
    assert lines[3] == "  - a: 1"


def test_text_output_scalar():
    stream = io.StringIO()
    write_result("hello", "text", stream=stream)
    assert stream.getvalue() == "hello\n"


def test_global_options_are_reordered_before_command():
    arguments = [
        "invoke",
        "manage_scene",
        "--format",
        "json",
        "--timeout",
        "5",
        "--dry-run",
        "--project",
        "Assets",
    ]
    assert cli._normalize_global_options(arguments) == [
        "--format",
        "json",
        "--timeout",
        "5",
        "--dry-run",
        "--project",
        "Assets",
        "invoke",
        "manage_scene",
    ]


def test_load_json_arguments_sources(tmp_path, monkeypatch):
    namespace = cli.build_parser().parse_args(["invoke", "tool", "--args-json", '{"a": 1}'])
    assert cli._load_json_arguments(namespace) == {"a": 1}

    args_file = tmp_path / "args.json"
    args_file.write_text('{"b": 2}', encoding="utf-8")
    namespace = cli.build_parser().parse_args(["invoke", "tool", "--args-file", str(args_file)])
    assert cli._load_json_arguments(namespace) == {"b": 2}

    monkeypatch.setattr(cli.sys, "stdin", io.StringIO('{"c": 3}'))
    namespace = cli.build_parser().parse_args(["invoke", "tool", "--stdin"])
    assert cli._load_json_arguments(namespace) == {"c": 3}

    namespace = cli.build_parser().parse_args(["invoke", "tool"])
    assert cli._load_json_arguments(namespace) == {}


def test_load_json_arguments_requires_object():
    namespace = cli.build_parser().parse_args(["invoke", "tool", "--args-json", "[1]"])
    with pytest.raises(ConfigError, match="must be an object"):
        cli._load_json_arguments(namespace)
    namespace = cli.build_parser().parse_args(["invoke", "tool", "--args-json", "{bad"])
    with pytest.raises(ConfigError, match="Invalid JSON from --args-json"):
        cli._load_json_arguments(namespace)


def _capture_cli_output(monkeypatch) -> dict:
    """Route main()'s write_result calls into an in-memory stream."""

    buffer: dict = {}
    real_write_result = cli.write_result

    def capturing(result, output_format, *, stream=None):
        stream = stream if stream is not None else io.StringIO()
        real_write_result(result, output_format, stream=stream)
        buffer["stream"] = stream

    monkeypatch.setattr(cli, "write_result", capturing)
    return buffer


def test_main_prints_single_json_value(monkeypatch):
    value = {"dryRun": True, "plan": {"command": "scene.hierarchy", "arguments": {}}}

    async def fake_dispatch(namespace, config):
        return value

    monkeypatch.setattr(cli, "_dispatch", fake_dispatch)
    buffer = _capture_cli_output(monkeypatch)
    cli.main(["invoke", "scene.hierarchy", "--dry-run", "--format", "json"])
    assert json.loads(buffer["stream"].getvalue()) == value


def test_main_error_exit_code_and_json_shape(monkeypatch):
    async def failing_dispatch(namespace, config):
        raise ConfigError("bad configuration")

    monkeypatch.setattr(cli, "_dispatch", failing_dispatch)
    buffer = _capture_cli_output(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        cli.main(["invoke", "tool", "--format", "json"])
    assert exc.value.code == 1
    payload = json.loads(buffer["stream"].getvalue())
    assert payload == {
        "success": False,
        "error": {"code": "configuration_error", "message": "bad configuration"},
    }


def test_main_error_text_goes_to_stderr(monkeypatch, capsys):
    async def failing_dispatch(namespace, config):
        raise ConfigError("bad configuration")

    monkeypatch.setattr(cli, "_dispatch", failing_dispatch)
    with pytest.raises(SystemExit) as exc:
        cli.main(["invoke", "tool"])
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Error: bad configuration" in captured.err


def test_main_instances_outputs_valid_json(monkeypatch, tmp_path):
    monkeypatch.setenv("UNITY_MCP_STATUS_DIR", str(tmp_path / "empty-registry"))
    buffer = _capture_cli_output(monkeypatch)
    cli.main(["instances", "--format", "json"])
    payload = json.loads(buffer["stream"].getvalue())
    assert isinstance(payload, dict)
    assert "count" in payload
    assert payload["instances"] == []


def test_main_text_output(monkeypatch):
    async def fake_dispatch(namespace, config):
        return {"count": 1, "instances": [{"id": "Game@abc", "status": "ready"}]}

    monkeypatch.setattr(cli, "_dispatch", fake_dispatch)
    buffer = _capture_cli_output(monkeypatch)
    cli.main(["instances"])
    output = buffer["stream"].getvalue()
    assert output.splitlines() == [
        "count: 1",
        "instances:",
        "  - id: Game@abc",
        "    status: ready",
    ]
