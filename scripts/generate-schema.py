from __future__ import annotations

import json
from pathlib import Path

from unity_mcp_cli.adapters import ADAPTERS
from unity_mcp_cli.errors import ExitCode


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]
    output = project_root / "docs" / "cli-schema.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    schema = {
        "schemaVersion": "unity-mcp-cli/schema@1",
        "cliVersion": "0.1.0",
        "globalOptions": {
            "profile": {"type": "string"},
            "project": {"type": "string"},
            "instance": {"type": "string"},
            "format": {"type": "string", "enum": ["text", "json"], "default": "text"},
            "timeout": {"type": "number", "exclusiveMinimum": 0, "default": 30},
            "verify": {"type": "boolean", "default": False},
            "dryRun": {"type": "boolean", "default": False},
            "session": {"type": "string"},
        },
        "stableCommands": [adapter.describe() for adapter in ADAPTERS],
        "dynamicSurfaces": {
            "tools": ["commands list", "commands search", "commands describe", "invoke"],
            "resources": ["resources list", "resources templates", "resources read"],
            "prompts": ["prompts list", "prompts get"],
        },
        "exitCodes": {item.name: int(item.value) for item in ExitCode},
    }
    output.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
