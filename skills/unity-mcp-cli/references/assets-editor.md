# Assets And Editor Adapters

Read this reference only for asset search/import or Play Mode controls. Confirm readiness first
through the core workflow in `SKILL.md`.

| Operation | Command |
|---|---|
| Search assets | `asset search --query t:Material` |
| Import asset | `asset import --path Assets/Models/Ship.fbx` |
| Enter Play Mode | `editor play` |
| Pause Play Mode | `editor pause` |
| Stop Play Mode | `editor stop` |

Examples:

```powershell
unity-mcp-cli --instance ProjectName@hash asset search --query t:Material --format json
unity-mcp-cli --instance ProjectName@hash asset import --path Assets/Models/Ship.fbx --dry-run --format json
unity-mcp-cli --instance ProjectName@hash editor play --dry-run --format json
```

Treat asset import and Play Mode changes as writes. Inspect `--dry-run` output before executing and
use `--verify` when the adapter supports it. Do not retry an import timeout until determining
whether Unity already completed the import.
