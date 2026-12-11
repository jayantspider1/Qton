@echo off
rem Compares KIRO with and without its lessons: 24 short tasks on a stand-in PC. Uses your Claude plan (Haiku).
set "KIRO_PY=%LOCALAPPDATA%\KIRO_Pro\venv\Scripts\python.exe"
if not exist "%KIRO_PY%" (
  echo KIRO Pro is not installed yet. Right-click setup.ps1 and choose "Run with PowerShell".
  pause
  exit /b 1
)
echo This runs 24 short test tasks with your Claude plan. It takes about 10 minutes.
echo Your own files and lessons are not touched. Close this window now if you do not want that.
pause
cd /d "%~dp0"
"%KIRO_PY%" -X utf8 run_benchmark.py pilot
pause
