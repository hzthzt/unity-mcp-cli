# unity-mcp-cli

[English](README.md) | 简体中文

`unity-mcp-cli` 是一个稳定、可脚本化的 Unity 命令行接口。它将 MCP Server 作为显式子进程
启动，同时提供稳定的 Unity 命令，以及完整的动态 MCP 工具、资源和提示词接口。

## 环境要求

- 正在运行的 Unity Editor，并已安装 MCP for Unity 且启用了桥接服务
- MCP for Unity 服务端可执行程序，通常为 `mcp-for-unity`
- 仅从源码或 Python 包安装时需要 Python 3.10 或更高版本

独立 Windows 可执行程序不需要单独安装 Python。安装程序会检查 `mcp-for-unity`，但不会安装
或升级这个外部依赖。

## 安装 Windows 发布版本

从同一个 GitHub Release 下载以下文件：

- `unity-mcp-cli-<version>-windows-x64.zip`
- `SHA256SUMS`

使用 `SHA256SUMS` 验证 ZIP 哈希，解压后通过 PowerShell 7 运行安装程序：

```powershell
Get-FileHash .\unity-mcp-cli-0.1.0-windows-x64.zip -Algorithm SHA256
Expand-Archive .\unity-mcp-cli-0.1.0-windows-x64.zip -DestinationPath .\unity-mcp-cli-0.1.0
Set-Location .\unity-mcp-cli-0.1.0
pwsh.exe -NoProfile -File .\install.ps1
```

默认的用户级安装位置为：

```text
%USERPROFILE%\.local\bin\unity-mcp-cli.exe
%CODEX_HOME%\skills\unity-mcp-cli
```

如果未设置 `CODEX_HOME`，Skill 将安装到
`%USERPROFILE%\.codex\skills\unity-mcp-cli`。安装程序会在需要时将 CLI 目录添加到当前用户的
`PATH`。安装完成后，请打开新终端并开始一个新的 Codex 对话。

验证命令：

```powershell
unity-mcp-cli --help
unity-mcp-cli instances --format json
```

从较新的解压发布包升级现有安装：

```powershell
pwsh.exe -NoProfile -File .\install.ps1 -Force
```

## 卸载

从解压后的发布包运行卸载程序：

```powershell
pwsh.exe -NoProfile -File .\uninstall.ps1
```

在源码检出目录中运行：

```powershell
pwsh.exe -NoProfile -File .\packaging\uninstall.ps1
```

卸载程序会删除 CLI 可执行文件和 Codex Skill，但会保留配置、会话元数据、日志和共享的
`.local\bin` 目录。仅当该 PATH 条目不再被其他工具使用时，才传入 `-RemovePathEntry`。

## 从源码安装

仅安装 Python CLI 入口：

```powershell
uv tool install .
unity-mcp-cli --help
```

从源码检出目录同时安装独立可执行程序和随附的 Codex Skill：

```powershell
pwsh.exe -NoProfile -File .\scripts\build-exe.ps1
pwsh.exe -NoProfile -File .\packaging\install.ps1
```

Skill 位于 `skills/unity-mcp-cli`，因此 Codex 的 Skill 安装器可以从公开或私有 GitHub 仓库
安装该目录。仅安装 Skill 不会安装 CLI 可执行程序。

开发环境：

```powershell
uv sync --extra dev
uv run unity-mcp-cli instances --format json
```

## 构建发布产物

使用 PowerShell 7 运行发布构建：

```powershell
pwsh.exe -NoProfile -File .\scripts\build-release.ps1
```

该脚本会同步锁定的开发环境、运行 Ruff 和全部测试、构建独立 Windows 可执行程序、wheel 和
源码分发包，并生成以下发布文件：

```text
dist/unity-mcp-cli-<version>-windows-x64.zip
dist/unity_mcp_cli-<version>-py3-none-any.whl
dist/unity_mcp_cli-<version>.tar.gz
dist/SHA256SUMS
```

将这四个文件附加到对应的 GitHub Release。ZIP 包含可执行程序、Codex Skill、安装程序、卸载
程序、README、许可证和版本标记。

## 常用命令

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

全局选项可以放在命令之前或之后。多个 Editor 同时运行时，请使用 `--project` 或 `--instance`。
写入命令会立即执行；使用 `--dry-run` 检查解析后的 MCP 调用，使用 `--verify` 执行适配器的
后置条件检查。

## 配置

配置按以下顺序合并，优先级从低到高：

1. 内置默认值
2. `%APPDATA%/unity-mcp-cli/config.json`
3. 当前目录或父目录中最近的 `.unity-mcp-cli.json`
4. 命令行选项

示例：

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

可以使用 `server.python` 加 `server.script` 代替 `server.executable`。CLI 不会构造 shell
命令；可执行程序、参数、工作目录和环境变量会分别传递给 MCP SDK。

## 持久会话

普通调用会创建并关闭一个 MCP stdio 会话。命名持久会话会保持 MCP Server 运行，以便重复
操作：

```powershell
unity-mcp-cli session start editor-work
unity-mcp-cli --session editor-work scene hierarchy --format json
unity-mcp-cli session list --format json
unity-mcp-cli session stop editor-work
```

本地守护进程仅监听回环地址，并要求每个会话提供随机令牌。运行时元数据和日志保存在平台的
用户运行时目录中。

## 退出码

| 代码 | 含义 |
|---:|---|
| 0 | 成功 |
| 1 | 参数或配置错误 |
| 2 | Unity 实例不存在或尚未就绪 |
| 3 | MCP Server 启动或通信失败 |
| 4 | Unity 工具执行失败 |
| 5 | 超时 |
| 6 | 批处理部分失败 |

## 许可证

[MIT + NO CLAUDE (MITNC-1.0)](LICENSE)
