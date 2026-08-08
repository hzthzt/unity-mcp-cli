[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$CliInstallDirectory = (Join-Path $env:USERPROFILE ".local\bin"),
    [string]$CodexHome = $(
        if ($env:CODEX_HOME) { $env:CODEX_HOME }
        else { Join-Path $env:USERPROFILE ".codex" }
    ),
    [switch]$Force,
    [switch]$SkipPathUpdate,
    [switch]$SkipDependencyCheck
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-FullPath([string]$Path) {
    return [System.IO.Path]::GetFullPath(
        $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    )
}

function Find-FirstExistingPath([string[]]$Candidates) {
    foreach ($candidate in $Candidates) {
        if (Test-Path -LiteralPath $candidate) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    return $null
}

$sourceExe = Find-FirstExistingPath @(
    (Join-Path $PSScriptRoot "bin\unity-mcp-cli.exe"),
    (Join-Path $PSScriptRoot "..\dist\unity-mcp-cli.exe")
)
$sourceSkill = Find-FirstExistingPath @(
    (Join-Path $PSScriptRoot "skill\unity-mcp-cli"),
    (Join-Path $PSScriptRoot "..\skills\unity-mcp-cli")
)

if (-not $sourceExe) {
    throw "unity-mcp-cli.exe was not found in the release bundle or repository dist directory."
}
if (-not $sourceSkill -or -not (Test-Path -LiteralPath (Join-Path $sourceSkill "SKILL.md"))) {
    throw "The unity-mcp-cli skill was not found in the release bundle or repository."
}

$cliDirectory = Get-FullPath $CliInstallDirectory
$codexRoot = Get-FullPath $CodexHome
$skillsDirectory = Join-Path $codexRoot "skills"
$cliTarget = Join-Path $cliDirectory "unity-mcp-cli.exe"
$skillTarget = Join-Path $skillsDirectory "unity-mcp-cli"

if ((Split-Path $skillTarget -Leaf) -ne "unity-mcp-cli") {
    throw "Unexpected skill target path: $skillTarget"
}
if ((Test-Path -LiteralPath $cliTarget) -and -not $Force) {
    throw "CLI already exists at $cliTarget. Re-run with -Force to upgrade it."
}
if ((Test-Path -LiteralPath $skillTarget) -and -not $Force) {
    throw "Skill already exists at $skillTarget. Re-run with -Force to upgrade it."
}

$description = "Install CLI to $cliTarget and skill to $skillTarget"
if (-not $PSCmdlet.ShouldProcess($description, "Install unity-mcp-cli")) {
    return
}

New-Item -ItemType Directory -Path $cliDirectory -Force | Out-Null
New-Item -ItemType Directory -Path $skillsDirectory -Force | Out-Null
Copy-Item -LiteralPath $sourceExe -Destination $cliTarget -Force

if (Test-Path -LiteralPath $skillTarget) {
    $expectedParent = Get-FullPath $skillsDirectory
    $actualParent = Get-FullPath (Split-Path $skillTarget -Parent)
    if ($actualParent -ine $expectedParent) {
        throw "Refusing to replace a skill outside the configured skills directory."
    }
    Remove-Item -LiteralPath $skillTarget -Recurse -Force
}
Copy-Item -LiteralPath $sourceSkill -Destination $skillTarget -Recurse

$pathAdded = $false
if (-not $SkipPathUpdate) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $pathParts = @($userPath -split ";" | Where-Object { $_ })
    $alreadyPresent = @(
        $pathParts | Where-Object { $_.TrimEnd("\") -ieq $cliDirectory.TrimEnd("\") }
    ).Count -gt 0
    if (-not $alreadyPresent) {
        $newUserPath = if ($userPath) { "$userPath;$cliDirectory" } else { $cliDirectory }
        [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
        $pathAdded = $true
    }
}

if (@($env:Path -split ";" | Where-Object {
    $_.TrimEnd("\") -ieq $cliDirectory.TrimEnd("\")
}).Count -eq 0) {
    $env:Path = "$cliDirectory;$env:Path"
}

& $cliTarget --help *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Installed CLI failed its --help verification."
}

if (-not $SkipDependencyCheck -and -not (Get-Command mcp-for-unity -ErrorAction SilentlyContinue)) {
    Write-Warning "mcp-for-unity is not on PATH. Configure a server profile before using Editor commands."
}

[pscustomobject]@{
    Cli = $cliTarget
    Skill = $skillTarget
    UserPathUpdated = $pathAdded
    RestartCodexRecommended = $true
}
