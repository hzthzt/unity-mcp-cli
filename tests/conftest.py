from __future__ import annotations

import sys
from pathlib import Path

import pytest

TEST_DIR = Path(__file__).resolve().parent
if str(TEST_DIR) not in sys.path:
    sys.path.insert(0, str(TEST_DIR))


@pytest.fixture(autouse=True)
def _isolate_platformdirs(monkeypatch, tmp_path):
    """Point platformdirs at a temporary location so tests never touch real user state."""

    def fake_user_config_path(appname: str, appauthor: bool | None = None) -> Path:
        return tmp_path / "user-config"

    def fake_user_runtime_path(
        appname: str,
        appauthor: bool | None = None,
        *,
        ensure_exists: bool = False,
    ) -> Path:
        path = tmp_path / "user-runtime"
        if ensure_exists:
            path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr("unity_mcp_cli.config.user_config_path", fake_user_config_path)
    monkeypatch.setattr("unity_mcp_cli.persistent.user_runtime_path", fake_user_runtime_path)
    yield
