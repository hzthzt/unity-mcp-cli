from __future__ import annotations

from enum import IntEnum
from typing import Any


class ExitCode(IntEnum):
    SUCCESS = 0
    USAGE = 1
    INSTANCE = 2
    MCP = 3
    UNITY = 4
    TIMEOUT = 5
    BATCH = 6


class CliError(Exception):
    exit_code = ExitCode.USAGE
    code = "cli_error"

    def __init__(self, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = {
            "success": False,
            "error": {"code": self.code, "message": self.message},
        }
        if self.details is not None:
            value["error"]["details"] = self.details
        return value


class ConfigError(CliError):
    code = "configuration_error"


class InstanceError(CliError):
    exit_code = ExitCode.INSTANCE
    code = "unity_instance_error"


class McpError(CliError):
    exit_code = ExitCode.MCP
    code = "mcp_error"


class UnityToolError(CliError):
    exit_code = ExitCode.UNITY
    code = "unity_tool_error"


class OperationTimeout(CliError):
    exit_code = ExitCode.TIMEOUT
    code = "timeout"


class BatchError(CliError):
    exit_code = ExitCode.BATCH
    code = "batch_failed"
