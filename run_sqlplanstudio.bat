@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment Python was not found: .venv\Scripts\python.exe
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m sqlplanstudio_for_pg
if errorlevel 1 (
    echo SQLPlanStudio exited with an error.
    pause
    exit /b 1
)
endlocal
