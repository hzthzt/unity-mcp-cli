# Scene And GameObject Adapters

Read this reference only for scene hierarchy/load/save or GameObject find/create/delete operations.
Confirm readiness first through the core workflow in `SKILL.md`.

| Operation | Command |
|---|---|
| Read active hierarchy | `scene hierarchy` |
| Load scene | `scene load --path Assets/Scenes/Main.unity` |
| Save active scene | `scene save` |
| Find GameObject | `gameobject find --name Player` |
| Create GameObject | `gameobject create --name Player` |
| Delete GameObject | `gameobject delete --id 12345` |

Append `--format json` to reads:

```powershell
unity-mcp-cli --instance ProjectName@hash scene hierarchy --format json
unity-mcp-cli --instance ProjectName@hash gameobject find --name Player --format json
```

Treat load, save, create, and delete as writes. Preview generated writes with `--dry-run`, then
execute without it and add `--verify` when supported:

```powershell
unity-mcp-cli --instance ProjectName@hash gameobject create --name Player --dry-run --format json
unity-mcp-cli --instance ProjectName@hash gameobject create --name Player --verify --format json
```

Save a scene only when persistence is requested. Never hand-edit scene or prefab YAML while the
Editor is reachable.
