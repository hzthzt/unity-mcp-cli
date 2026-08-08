[CmdletBinding()]
param(
    [string]$Version,
    [switch]$SkipQualityChecks,
    [switch]$SkipBuild
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot

function Invoke-External([scriptblock]$Command, [string]$FailureMessage) {
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw $FailureMessage
    }
}

Push-Location $projectRoot
try {
    if (-not $Version) {
        $Version = (& uv version --short).Trim()
        if ($LASTEXITCODE -ne 0) { throw "Unable to read the project version." }
    }
    if ($Version -notmatch "^[0-9A-Za-z][0-9A-Za-z.+-]*$") {
        throw "Invalid release version: $Version"
    }

    Invoke-External { uv sync --extra dev --locked } "uv sync failed."

    if (-not $SkipQualityChecks) {
        Invoke-External { uv run ruff check . } "Ruff check failed."
        Invoke-External { uv run ruff format --check . } "Ruff format check failed."
        Invoke-External { uv run python -m pytest } "Tests failed."
    }

    if (-not $SkipBuild) {
        Invoke-External {
            & pwsh.exe -NoProfile -File "$projectRoot\scripts\build-exe.ps1" -SkipSync
        } "Standalone executable build failed."
        Invoke-External { uv build } "Python package build failed."
    }

    $exe = Join-Path $projectRoot "dist\unity-mcp-cli.exe"
    $wheel = @(Get-ChildItem -LiteralPath "$projectRoot\dist" -Filter "unity_mcp_cli-$Version-*.whl")
    $sdist = @(Get-ChildItem -LiteralPath "$projectRoot\dist" -Filter "unity_mcp_cli-$Version.tar.gz")
    $skill = Join-Path $projectRoot "skills\unity-mcp-cli"

    if (-not (Test-Path -LiteralPath $exe)) { throw "Missing standalone executable: $exe" }
    if ($wheel.Count -ne 1) { throw "Expected one wheel for version $Version." }
    if ($sdist.Count -ne 1) { throw "Expected one sdist for version $Version." }
    if (-not (Test-Path -LiteralPath "$skill\SKILL.md")) { throw "Missing packaged skill." }

    $releaseName = "unity-mcp-cli-$Version-windows-x64"
    $releaseRoot = Join-Path $projectRoot "build\release"
    $stage = Join-Path $releaseRoot $releaseName
    $releaseRootFull = [System.IO.Path]::GetFullPath($releaseRoot).TrimEnd("\") + "\"
    $stageFull = [System.IO.Path]::GetFullPath($stage)
    if (-not $stageFull.StartsWith($releaseRootFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Unexpected release staging path: $stageFull"
    }

    if (Test-Path -LiteralPath $stage) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
    New-Item -ItemType Directory -Path "$stage\bin" -Force | Out-Null
    New-Item -ItemType Directory -Path "$stage\skill" -Force | Out-Null

    Copy-Item -LiteralPath $exe -Destination "$stage\bin\unity-mcp-cli.exe"
    Copy-Item -LiteralPath $skill -Destination "$stage\skill\unity-mcp-cli" -Recurse
    Copy-Item -LiteralPath "$projectRoot\packaging\install.ps1" -Destination "$stage\install.ps1"
    Copy-Item -LiteralPath "$projectRoot\packaging\uninstall.ps1" -Destination "$stage\uninstall.ps1"
    Copy-Item -LiteralPath "$projectRoot\LICENSE" -Destination "$stage\LICENSE"
    Copy-Item -LiteralPath "$projectRoot\README.md" -Destination "$stage\README.md"
    Set-Content -LiteralPath "$stage\VERSION" -Value $Version -Encoding ascii

    $zip = Join-Path $projectRoot "dist\$releaseName.zip"
    if (Test-Path -LiteralPath $zip) {
        Remove-Item -LiteralPath $zip -Force
    }
    Compress-Archive -Path "$stage\*" -DestinationPath $zip -CompressionLevel Optimal

    $checksumPath = Join-Path $projectRoot "dist\SHA256SUMS"
    $artifacts = @($zip, $wheel[0].FullName, $sdist[0].FullName)
    $checksumLines = foreach ($artifact in $artifacts) {
        $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $artifact).Hash.ToLowerInvariant()
        "$hash *$(Split-Path $artifact -Leaf)"
    }
    Set-Content -LiteralPath $checksumPath -Value $checksumLines -Encoding ascii

    [pscustomobject]@{
        Version = $Version
        ReleaseZip = $zip
        Wheel = $wheel[0].FullName
        SourceDistribution = $sdist[0].FullName
        Checksums = $checksumPath
    }
} finally {
    Pop-Location
}
