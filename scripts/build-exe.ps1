param(
    [switch]$SkipSync
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

Push-Location $ProjectRoot
try {
    if (-not $SkipSync) {
        uv sync --extra dev
        if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }
    }

    uv run pyinstaller `
        --noconfirm `
        --clean `
        --onefile `
        --name unity-mcp-cli `
        --paths "$ProjectRoot\src" `
        "$ProjectRoot\scripts\pyinstaller_entry.py"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

    Copy-Item -Force "$ProjectRoot\unity-mcp-cli.cmd" "$ProjectRoot\dist\unity-mcp-cli.cmd"
    Write-Output "$ProjectRoot\dist\unity-mcp-cli.exe"
} finally {
    Pop-Location
}
