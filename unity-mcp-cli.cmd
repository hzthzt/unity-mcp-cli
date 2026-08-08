@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
if exist "%SCRIPT_DIR%unity-mcp-cli.exe" (
  "%SCRIPT_DIR%unity-mcp-cli.exe" %*
  exit /b %ERRORLEVEL%
)
py -m unity_mcp_cli %*
exit /b %ERRORLEVEL%
