# Dynamic Tools, Resources, And Prompts

Read this reference only when no stable adapter fits, or when working with MCP resources or prompts.
Confirm readiness first through the core workflow in `SKILL.md`.

## Discover And Invoke Tools

```powershell
unity-mcp-cli commands list --format json
unity-mcp-cli commands search scene --format json
unity-mcp-cli commands describe manage_scene --format json
unity-mcp-cli invoke manage_scene --args-json '{"action":"get_active"}' --format json
unity-mcp-cli invoke manage_scene --args-file params.json --format json
Get-Content params.json | unity-mcp-cli invoke manage_scene --stdin --format json
```

Describe every unfamiliar tool before its first invocation. Do not guess names or argument schemas.
The CLI automatically activates a hidden MCP tool group containing the requested tool and refreshes
the advertised schema for that session.

Treat a dynamic call as a write whenever its advertised schema or description indicates side
effects. Use `--dry-run` when supported and verify the result with a read-only operation.

## Resources And Prompts

```powershell
unity-mcp-cli resources list --format json
unity-mcp-cli resources read mcpforunity://editor/state --format json
unity-mcp-cli prompts list --format json
unity-mcp-cli prompts get --help
```

Use `--help` before an unfamiliar resource or prompt operation. Parse only the required fields and
honor pagination or truncation metadata.
