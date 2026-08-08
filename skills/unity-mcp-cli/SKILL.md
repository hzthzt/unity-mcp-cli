---
name: unity-mcp-cli
description: "Use the installed unity-mcp-cli to control a running Unity Editor through MCP for Unity: discover and select instances, inspect readiness and hierarchy, modify scenes and GameObjects, search or import assets, control play mode, run tests or builds, invoke dynamic MCP tools, read resources, use prompts, run batches, or manage persistent sessions."
---

# Unity MCP CLI

Use `unity-mcp-cli` only for MCP for Unity operations against a running Editor. Use `$unity-cli`
for Editor installation, project lifecycle, modules, licenses, authentication, releases, or
official Pipeline integration.

## Initialize

1. Confirm the installed command:

```powershell
Get-Command unity-mcp-cli
unity-mcp-cli --help
```

2. Discover live instances:

```powershell
unity-mcp-cli instances --format json
```

3. Allow automatic selection only for exactly one live instance. Otherwise pass
   `--instance ProjectName@hash` or `--project C:\full\project\path`; never guess or substitute an
   explicitly requested instance.

4. Confirm readiness before any Editor operation:

```powershell
unity-mcp-cli --instance ProjectName@hash status --format json
```

5. Read only the matching reference below, then follow its execution and safety rules.

## Route By Operation

| Need | Read |
|---|---|
| Installation path, instance selection, global options, readiness, command discovery | [connection.md](references/connection.md) |
| Scene hierarchy/load/save and GameObject find/create/delete | [scene-gameobjects.md](references/scene-gameobjects.md) |
| Asset search/import and Editor play/pause/stop | [assets-editor.md](references/assets-editor.md) |
| Edit/Play Mode tests and platform builds | [tests-builds.md](references/tests-builds.md) |
| Dynamic tools, generic invoke, resources, prompts | [dynamic-tools.md](references/dynamic-tools.md) |
| Sequential batches and named persistent sessions | [batch-sessions.md](references/batch-sessions.md) |
| Exit-code meanings and retry guidance | [exit-codes.md](references/exit-codes.md) |

Load no unrelated reference. When examples differ from the installed CLI, use `--help`,
`commands list`, and `commands describe` as the authoritative command shape.
