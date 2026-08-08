# Batches And Persistent Sessions

Read this reference only for sequential batch execution or named persistent sessions.

## Batch Format

A batch runs over one MCP session and fails fast by default:

```json
{
  "continueOnError": false,
  "commands": [
    {"command": "scene.hierarchy", "arguments": {}},
    {"command": "manage_scene", "arguments": {"action": "get_active"}}
  ]
}
```

```powershell
unity-mcp-cli batch commands.json --format json
```

Keep `continueOnError` false unless independent cleanup or diagnostic steps must continue. On a
partial failure, inspect completed results before deciding which steps are safe to repeat.

## Named Sessions

Use a named session only when several consecutive calls justify MCP Server startup cost:

```powershell
unity-mcp-cli session start editor-work
unity-mcp-cli --session editor-work scene hierarchy --format json
unity-mcp-cli session list --format json
unity-mcp-cli session stop editor-work
```

Stop the session after use. Runtime metadata and logs remain local; session tokens are secrets and
are never shown by `session list`.
