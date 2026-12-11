# KIRO Pro setup (only needed on a new PC or to repair the install).
# Right-click this file -> "Run with PowerShell".
# 1. Creates a private Python environment in %LOCALAPPDATA%\KIRO_Pro\venv (outside OneDrive).
# 2. Installs KIRO's Python packages with the system pip (it trusts the Windows certificate store,
#    which matters when Norton or a company proxy scans HTTPS). This includes claude-agent-sdk,
#    which contains the Claude program KIRO signs in with (your Claude Pro/Max subscription).

$ErrorActionPreference = "Stop"
$base = Join-Path $env:LOCALAPPDATA "KIRO_Pro"
$venvPy = Join-Path $base "venv\Scripts\python.exe"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

New-Item -ItemType Directory -Force (Join-Path $base "data"), (Join-Path $base "claude_config") | Out-Null

Write-Host "Step 1/2: Python environment" -ForegroundColor Cyan
if (-not (Test-Path $venvPy)) { python -m venv (Join-Path $base "venv") }

Write-Host "Step 2/2: Python packages (about 400 MB, this can take a few minutes)" -ForegroundColor Cyan
python -m pip --python $venvPy install --upgrade pip
python -m pip --python $venvPy install -r (Join-Path $here "requirements.txt")
# If this step fails with "Connection broken: InvalidChunkLength", the antivirus HTTPS scanner broke a
# download. Run the same line again; if it keeps failing on the 'mcp' package, see README (Troubleshooting).

$claude = Join-Path $base "venv\Lib\site-packages\claude_agent_sdk\_bundled\claude.exe"
& $claude --version

Write-Host ""
Write-Host "Done. Start KIRO Pro with start_kiro.bat, then Settings -> Sign in with Claude." -ForegroundColor Green
Read-Host "Press Enter to close"
