# unity-mcp-cli

English | [简体中文](README.zh-CN.md)

`unity-mcp-cli` is a stable, scriptable command line interface for Unity. It starts an
MCP Server as an explicit subprocess and exposes both stable Unity commands and the full
dynamic MCP tools, resources, and prompts surface.

## Requirements

- A running Unity Editor with MCP for Unity installed and its bridge enabled
- An MCP for Unity server executable, normally `mcp-for-unity`
- Python 3.10 or newer only when installing from source or a Python package

The standalone Windows executable does not require a separate Python installation. The installer
checks for `mcp-for-unity` but does not install or upgrade that external dependency.

## Install a Windows release

Download these files from the same GitHub Release:

- `unity-mcp-cli-<version>-windows-x64.zip`
- `SHA256SUMS`

Verify the ZIP hash against `SHA256SUMS`, extract it, and run the installer with PowerShell 7:

```powershell
Get-FileHash .\unity-mcp-cli-0.1.0-windows-x64.zip -Algorithm SHA256
Expand-Archive .\unity-mcp-cli-0.1.0-windows-x64.zip -DestinationPath .\unity-mcp-cli-0.1.0
Set-Location .\unity-mcp-cli-0.1.0
pwsh.exe -NoProfile -File .\install.ps1
```

The default user-level destinations are:

```text
%USERPROFILE%\.local\bin\unity-mcp-cli.exe
%CODEX_HOME%\skills\unity-mcp-cli
```

When `CODEX_HOME` is unset, the skill is installed under
`%USERPROFILE%\.codex\skills\unity-mcp-cli`. The installer adds the CLI directory to the current
user's `PATH` when needed. Open a new terminal and start a new Codex turn after installation.

Verify the command:

```powershell
unity-mcp-cli --help
unity-mcp-cli instances --format json
```

Upgrade an existing installation from a newer extracted release:

```powershell
pwsh.exe -NoProfile -File .\install.ps1 -Force
```

## Uninstall

Run the uninstaller from an extracted release:

```powershell
pwsh.exe -NoProfile -File .\uninstall.ps1
```

From a source checkout, use:

```powershell
pwsh.exe -NoProfile -File .\packaging\uninstall.ps1
```

The uninstaller removes the CLI executable and Codex skill. It preserves configuration, session
metadata, logs, and the shared `.local\bin` directory. Pass `-RemovePathEntry` only when that path
entry is no longer used by other tools.

## Install from source

Install only the Python CLI entry point:

```powershell
uv tool install .
unity-mcp-cli --help
```

To install both the standalone executable and the bundled Codex skill from a checkout:

```powershell
pwsh.exe -NoProfile -File .\scripts\build-exe.ps1
pwsh.exe -NoProfile -File .\packaging\install.ps1
```

The skill is stored in `skills/unity-mcp-cli` so Codex's skill installer can install that directory
from a public or private GitHub repository. Installing the skill alone does not install the CLI
executable.

For development:

```powershell
uv sync --extra dev
uv run unity-mcp-cli instances --format json
```

## Build release artifacts

Run the release build with PowerShell 7:

```powershell
pwsh.exe -NoProfile -File .\scripts\build-release.ps1
```

The script synchronizes the locked development environment, runs Ruff and all tests, builds the
standalone Windows executable, wheel, and source distribution, and writes these release files:

```text
dist/unity-mcp-cli-<version>-windows-x64.zip
dist/unity_mcp_cli-<version>-py3-none-any.whl
dist/unity_mcp_cli-<version>.tar.gz
dist/SHA256SUMS
```

Attach all four files to the matching GitHub Release. The ZIP contains the executable, Codex skill,
installer, uninstaller, README, license, and version marker.

## Common commands

```powershell
unity-mcp-cli instances --format json
unity-mcp-cli status --format json
unity-mcp-cli commands list --format json
unity-mcp-cli scene hierarchy --format json
unity-mcp-cli gameobject create --name Player --verify --format json
unity-mcp-cli invoke manage_scene --args-json '{"action":"get_active"}' --format json
unity-mcp-cli resources read mcpforunity://editor/state --format json
unity-mcp-cli batch examples/batch.json --format json
```

Global options may appear before or after a command. Use `--project` or `--instance` whenever
multiple Editors are running. Write commands execute immediately; use `--dry-run` to inspect the
resolved MCP call and `--verify` to perform the adapter's postcondition check.

## Configuration

Configuration is merged in this order, from lowest to highest priority:

1. Built-in defaults
2. `%APPDATA%/unity-mcp-cli/config.json`
3. The nearest `.unity-mcp-cli.json` in the current directory or a parent
4. Command line options

Example:

```json
{
  "defaultProfile": "local",
  "profiles": {
    "local": {
      "server": {
        "executable": "C:/Users/me/.local/bin/uvx.exe",
        "args": [
          "--from",
          "mcpforunityserver==9.6.8",
          "mcp-for-unity",
          "--transport",
          "stdio"
        ],
        "env": {}
      },
      "timeout": 30
    }
  }
}
```

`server.python` plus `server.script` can be used instead of `server.executable`. The CLI never
constructs a shell command; executable, arguments, working directory, and environment are passed
to the MCP SDK separately.

## Persistent sessions

Normal calls create and close one MCP stdio session. A named persistent session keeps the MCP
Server alive for repeated work:

```powershell
unity-mcp-cli session start editor-work
unity-mcp-cli --session editor-work scene hierarchy --format json
unity-mcp-cli session list --format json
unity-mcp-cli session stop editor-work
```

The local daemon listens only on loopback and requires a random per-session token. Runtime metadata
and logs are stored in the platform user runtime directory.

## Exit codes

| Code | Meaning |
|---:|---|
| 0 | Success |
| 1 | Argument or configuration error |
| 2 | Unity instance missing or not ready |
| 3 | MCP Server startup or communication failure |
| 4 | Unity tool failure |
| 5 | Timeout |
| 6 | Batch partially failed |

## License

[MIT + NO CLAUDE (MITNC-1.0)](LICENSE)
