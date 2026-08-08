from __future__ import annotations

import json
from pathlib import Path

import pytest

from unity_mcp_cli.config import (
    ServerConfig,
    find_project_config,
    load_config,
    user_config_file,
)
from unity_mcp_cli.errors import ConfigError


def _write_user_config(monkeypatch, tmp_path, value) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    monkeypatch.setattr("unity_mcp_cli.config.user_config_file", lambda: path)
    return path


def test_defaults(monkeypatch, tmp_path):
    _write_user_config(monkeypatch, tmp_path, {})
    app = load_config(cwd=tmp_path)
    assert app.profile == "default"
    assert app.server.executable == "mcp-for-unity"
    assert app.server.args == ("--transport", "stdio")
    assert app.server.env == {}
    assert app.server.cwd is None
    assert app.server.python is None
    assert app.server.script is None
    assert app.timeout == 30.0
    assert app.project is None
    assert app.instance is None
    assert app.registry_dir == (Path.home() / ".unity-mcp").resolve()


def test_user_config_isolation(monkeypatch, tmp_path):
    """The conftest isolates platformdirs, so the real user config is never read."""

    assert user_config_file() == tmp_path / "user-config" / "config.json"


def test_priority_cli_over_project_over_user(monkeypatch, tmp_path):
    _write_user_config(
        monkeypatch,
        tmp_path,
        {
            "server": {"executable": "user-exe", "args": ["--user"]},
            "project": "user/project",
            "instance": "user-instance",
            "timeout": 11,
            "defaultProfile": "default",
            "profiles": {"default": {"server": {"env": {"USER_ONLY": "1"}}}},
        },
    )
    (tmp_path / ".unity-mcp-cli.json").write_text(
        json.dumps(
            {
                "server": {"args": ["--project-arg"], "env": {"PROJECT": "1"}},
                "project": "project/project",
                "timeout": 22,
            }
        ),
        encoding="utf-8",
    )
    app = load_config(
        cwd=tmp_path,
        project="cli/project",
        instance="cli-instance",
        timeout=33,
    )
    assert app.server.executable == "user-exe"
    assert app.server.args == ("--project-arg",)
    assert app.server.env == {"USER_ONLY": "1", "PROJECT": "1"}
    assert app.project == Path("cli/project").resolve()
    assert app.instance == "cli-instance"
    assert app.timeout == 33.0


def test_project_default_profile_overrides_user(monkeypatch, tmp_path):
    _write_user_config(
        monkeypatch,
        tmp_path,
        {
            "defaultProfile": "alpha",
            "profiles": {"alpha": {"timeout": 5}, "beta": {"timeout": 9}},
        },
    )
    (tmp_path / ".unity-mcp-cli.json").write_text(
        json.dumps({"defaultProfile": "beta"}), encoding="utf-8"
    )
    assert load_config(cwd=tmp_path).profile == "beta"
    assert load_config(cwd=tmp_path).timeout == 9.0
    assert load_config(cwd=tmp_path, profile="alpha").timeout == 5.0


def test_profile_selection_from_user(monkeypatch, tmp_path):
    _write_user_config(
        monkeypatch,
        tmp_path,
        {
            "profiles": {
                "fast": {"timeout": 1, "server": {"executable": "fast-exe"}},
                "slow": {"timeout": 60},
            }
        },
    )
    app = load_config(cwd=tmp_path, profile="fast")
    assert app.profile == "fast"
    assert app.timeout == 1.0
    assert app.server.executable == "fast-exe"


def test_find_project_config_walks_up(tmp_path, tmp_path_factory):
    (tmp_path / ".unity-mcp-cli.json").write_text("{}", encoding="utf-8")
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert find_project_config(nested) == tmp_path / ".unity-mcp-cli.json"
    # A missing directory below the config still resolves through its parents.
    assert find_project_config(tmp_path / "missing-dir") == tmp_path / ".unity-mcp-cli.json"
    # A directory tree with no project config anywhere returns None.
    elsewhere = tmp_path_factory.mktemp("no-config")
    assert find_project_config(elsewhere) is None


def test_server_script_process_arguments():
    server = ServerConfig(
        executable="ignored",
        args=("--transport", "stdio", "--port", "9000"),
        python="py-3.13",
        script=r"C:\tools\mcp_server.py",
    )
    assert server.process() == (
        "py-3.13",
        [r"C:\tools\mcp_server.py", "--transport", "stdio", "--port", "9000"],
    )


def test_server_executable_process_arguments():
    server = ServerConfig(executable="uvx", args=("--from", "mcp-for-unity", "mcp-for-unity"))
    assert server.process() == ("uvx", ["--from", "mcp-for-unity", "mcp-for-unity"])


def test_load_config_preserves_explicit_server_parameters(monkeypatch, tmp_path):
    _write_user_config(
        monkeypatch,
        tmp_path,
        {
            "server": {
                "executable": "ignored",
                "python": "py3",
                "script": "server.py",
                "args": ["--a", "--b"],
                "env": {"FAKE": "1"},
                "cwd": "workdir",
            }
        },
    )
    app = load_config(cwd=tmp_path)
    assert app.server.python == "py3"
    assert app.server.script == "server.py"
    assert app.server.args == ("--a", "--b")
    assert app.server.env == {"FAKE": "1"}
    assert app.server.cwd == Path("workdir").resolve()
    assert app.server.process() == ("py3", ["server.py", "--a", "--b"])


def test_registry_dir_priority(monkeypatch, tmp_path):
    _write_user_config(monkeypatch, tmp_path, {})
    monkeypatch.setenv("UNITY_MCP_STATUS_DIR", str(tmp_path / "env-reg"))
    assert load_config(cwd=tmp_path).registry_dir == (tmp_path / "env-reg").resolve()
    _write_user_config(
        monkeypatch,
        tmp_path,
        {"registryDir": "~/tilde-registry", "server": {}, "timeout": 5},
    )
    assert load_config(cwd=tmp_path).registry_dir == (
        Path("~/tilde-registry").expanduser().resolve()
    )


def test_server_must_be_object(monkeypatch, tmp_path):
    _write_user_config(monkeypatch, tmp_path, {"server": ["not", "an", "object"]})
    with pytest.raises(ConfigError, match="'server' configuration must be a JSON object"):
        load_config(cwd=tmp_path)


def test_args_must_be_string_list(monkeypatch, tmp_path):
    _write_user_config(monkeypatch, tmp_path, {"server": {"args": "stdio"}})
    with pytest.raises(ConfigError, match="server.args must be an array of strings"):
        load_config(cwd=tmp_path)
    _write_user_config(monkeypatch, tmp_path, {"server": {"args": ["ok", 42]}})
    with pytest.raises(ConfigError, match="server.args must be an array of strings"):
        load_config(cwd=tmp_path)


def test_env_must_be_string_map(monkeypatch, tmp_path):
    _write_user_config(monkeypatch, tmp_path, {"server": {"env": ["A"]}})
    with pytest.raises(ConfigError, match="server.env must be an object"):
        load_config(cwd=tmp_path)
    _write_user_config(monkeypatch, tmp_path, {"server": {"env": {"A": 1}}})
    with pytest.raises(ConfigError, match="server.env must be an object"):
        load_config(cwd=tmp_path)


def test_timeout_validation(monkeypatch, tmp_path):
    _write_user_config(monkeypatch, tmp_path, {"timeout": "soon"})
    with pytest.raises(ConfigError, match="timeout must be a number"):
        load_config(cwd=tmp_path)
    _write_user_config(monkeypatch, tmp_path, {"timeout": 0})
    with pytest.raises(ConfigError, match="timeout must be greater than zero"):
        load_config(cwd=tmp_path)


def test_profile_must_be_object(monkeypatch, tmp_path):
    _write_user_config(
        monkeypatch,
        tmp_path,
        {"defaultProfile": "x", "profiles": {"x": "not-an-object"}},
    )
    with pytest.raises(ConfigError, match="Profile 'x' must be a JSON object"):
        load_config(cwd=tmp_path)


def test_invalid_config_file(monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr("unity_mcp_cli.config.user_config_file", lambda: path)
    with pytest.raises(ConfigError, match="Cannot read configuration file"):
        load_config(cwd=tmp_path)


def test_config_file_must_be_object(monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    path.write_text("[1, 2]", encoding="utf-8")
    monkeypatch.setattr("unity_mcp_cli.config.user_config_file", lambda: path)
    with pytest.raises(ConfigError, match="must contain a JSON object"):
        load_config(cwd=tmp_path)


def test_project_path_type_validation(monkeypatch, tmp_path):
    _write_user_config(monkeypatch, tmp_path, {})
    (tmp_path / ".unity-mcp-cli.json").write_text(
        json.dumps({"project": {"nested": True}}), encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="Expected a path string"):
        load_config(cwd=tmp_path)
