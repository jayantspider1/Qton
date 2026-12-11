@echo off
rem Starts KIRO Pro (desktop window, no console).
set "KIRO_PY=%LOCALAPPDATA%\KIRO_Pro\venv\Scripts\pythonw.exe"
if not exist "%KIRO_PY%" (
  echo KIRO Pro is not installed yet. Right-click setup.ps1 and choose "Run with PowerShell".
  pause
  exit /b 1
)
cd /d "%~dp0"
start "" "%KIRO_PY%" "%~dp0main.py"
