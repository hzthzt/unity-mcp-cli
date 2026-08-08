# Tests And Builds

Read this reference only for Unity test runs or player builds. Confirm readiness first through the
core workflow in `SKILL.md`.

| Operation | Command |
|---|---|
| Run Edit Mode tests | `tests run --mode edit` |
| Run Play Mode tests | `tests run --mode play` |
| Build Windows 64-bit player | `build run --target windows64` |

Use the installed command's help before choosing an unfamiliar mode or build target:

```powershell
unity-mcp-cli tests run --help
unity-mcp-cli build run --help
```

Examples:

```powershell
unity-mcp-cli --instance ProjectName@hash tests run --mode edit --format json
unity-mcp-cli --instance ProjectName@hash build run --target windows64 --format json
```

Tests and builds are stateful and may be long-running. Set an explicit timeout when needed, inspect
the structured result, and do not retry a timeout until checking whether the original operation is
still running or already completed.
