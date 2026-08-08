[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$CliInstallDirectory = (Join-Path $env:USERPROFILE ".local\bin"),
    [string]$CodexHome = $(
        if ($env:CODEX_HOME) { $env:CODEX_HOME }
        else { Join-Path $env:USERPROFILE ".codex" }
    ),
    [switch]$KeepCli,
    [switch]$KeepSkill,
    [switch]$RemovePathEntry
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-FullPath([string]$Path) {
    return [System.IO.Path]::GetFullPath(
        $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    )
}

$cliDirectory = Get-FullPath $CliInstallDirectory
$codexRoot = Get-FullPath $CodexHome
$skillsDirectory = Join-Path $codexRoot "skills"
$cliTarget = Join-Path $cliDirectory "unity-mcp-cli.exe"
$skillTarget = Join-Path $skillsDirectory "unity-mcp-cli"

if ((Split-Path $cliTarget -Leaf) -ne "unity-mcp-cli.exe") {
    throw "Unexpected CLI target path: $cliTarget"
}
if ((Split-Path $skillTarget -Leaf) -ne "unity-mcp-cli") {
    throw "Unexpected skill target path: $skillTarget"
}

$description = "Remove unity-mcp-cli from the configured user locations"
if (-not $PSCmdlet.ShouldProcess($description, "Uninstall unity-mcp-cli")) {
    return
}

$cliRemoved = $false
$skillRemoved = $false
$pathRemoved = $false

if (-not $KeepCli -and (Test-Path -LiteralPath $cliTarget)) {
    Remove-Item -LiteralPath $cliTarget -Force
    $cliRemoved = $true
}

if (-not $KeepSkill -and (Test-Path -LiteralPath $skillTarget)) {
    $expectedParent = Get-FullPath $skillsDirectory
    $actualParent = Get-FullPath (Split-Path $skillTarget -Parent)
    if ($actualParent -ine $expectedParent) {
        throw "Refusing to remove a skill outside the configured skills directory."
    }
    Remove-Item -LiteralPath $skillTarget -Recurse -Force
    $skillRemoved = $true
}

if ($RemovePathEntry) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $remaining = @(
        $userPath -split ";" | Where-Object {
            $_ -and $_.TrimEnd("\") -ine $cliDirectory.TrimEnd("\")
        }
    )
    $newUserPath = $remaining -join ";"
    if ($newUserPath -ne $userPath) {
        [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
        $pathRemoved = $true
    }
}

[pscustomobject]@{
    CliRemoved = $cliRemoved
    SkillRemoved = $skillRemoved
    UserPathEntryRemoved = $pathRemoved
    RuntimeDataPreserved = $true
}
