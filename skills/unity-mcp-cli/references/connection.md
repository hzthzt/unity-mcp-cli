# Connection And Readiness

Read this reference to locate the CLI, discover or select an Editor, inspect readiness, or use a
global option.

## Availability

The standalone Windows executable is installed at
`%USERPROFILE%\.local\bin\unity-mcp-cli.exe`, and that directory is on `PATH`.

```powershell
Get-Command unity-mcp-cli
unity-mcp-cli --help
unity-mcp-cli instances --format json
```

Registry discovery reads `%USERPROFILE%\.unity-mcp` or `UNITY_MCP_STATUS_DIR` and validates each
candidate with a framed ping. Stable instance IDs have the form `ProjectName@hash`.

- Allow automatic selection for exactly one live instance.
- With multiple instances, pass `--instance ProjectName@hash` or `--project C:\full\project\path`.
- With no live instance, report that the Editor or bridge is unavailable; do not start Unity.
- When an explicit instance is missing, stop instead of falling back to another instance.

## Global Options

Global options may appear before or after a command:

```text
--profile NAME
--project PATH
--instance ID
--format text|json
--timeout SECONDS
--verify
--dry-run
--session NAME
```

For agent and CI calls, request `--format json` and parse stdout only. MCP Server logs use stderr;
stdout contains one JSON value.

## Readiness And Discovery

```powershell
unity-mcp-cli --instance ProjectName@hash status --format json
unity-mcp-cli --instance ProjectName@hash commands list --format json
unity-mcp-cli --instance ProjectName@hash commands search scene --format json
unity-mcp-cli --instance ProjectName@hash commands describe manage_scene --format json
```

Do not issue writes unless `status` reports ready. Treat compilation, domain reload, or an
unavailable bridge as a temporary readiness failure.
