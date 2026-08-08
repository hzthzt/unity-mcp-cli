# Usage reference

## Instance selection

`instances` reads the Unity MCP registry from `~/.unity-mcp` or
`UNITY_MCP_STATUS_DIR`, validates each candidate with the Unity framed ping,
and returns only live Editors. A stable ID has the form `ProjectName@hash`.

If one Editor is live it is selected automatically. If more than one is live,
pass either `--instance ProjectName@hash` or `--project C:/path/to/project`.
The CLI never starts or stops Unity implicitly.

## MCP Server process

The default process is:

```text
mcp-for-unity --transport stdio
```

Use a profile when the Server should be pinned through `uvx`:

```json
{
  "profiles": {
    "pinned": {
      "server": {
        "executable": "C:/Users/me/.local/bin/uvx.exe",
        "args": [
          "--from",
          "mcpforunityserver==9.6.8",
          "mcp-for-unity",
          "--transport",
          "stdio"
        ]
      }
    }
  }
}
```

The CLI passes executable, argument list, environment, and working directory
directly to `StdioServerParameters`. Server logs remain on stderr; JSON mode
writes exactly one JSON value to stdout.

## Generic invocation

All advertised MCP tools can be called without a dedicated adapter:

```powershell
unity-mcp-cli commands search scene --format json
unity-mcp-cli commands describe manage_scene --format json
unity-mcp-cli invoke manage_scene --args-json '{"action":"get_active"}' --format json
unity-mcp-cli invoke manage_scene --args-file params.json --format json
Get-Content params.json | unity-mcp-cli invoke manage_scene --stdin --format json
```

MCP for Unity can hide tool groups by default. The CLI reads `manage_tools`,
activates the group containing the requested tool for that MCP session, then
refreshes the advertised tool schema before calling it.

## Batch format

A batch is an array of steps or an object with `commands` and optional
`continueOnError`. Steps run in order over one MCP session.

```json
{
  "continueOnError": false,
  "commands": [
    {"command": "scene.hierarchy", "arguments": {}},
    {"command": "manage_scene", "arguments": {"action": "get_active"}}
  ]
}
```

The default is fail-fast. Any failed step produces exit code 6 and includes
all completed step results in the structured error details.

## Agent and CI guidance

- Always use `--format json` and parse stdout only.
- Set `--project` or `--instance` in multi-project environments.
- Use `--dry-run` before generated write operations.
- Use `--verify` when the stable adapter defines a postcondition check.
- Prefer a normal one-shot call in CI. Use a named session only for several
  consecutive operations where Server startup cost is material.
- Treat exit codes 2 and 5 as potentially retryable readiness failures. Do not
  retry configuration errors or ambiguous instance selection without changing
  inputs.
