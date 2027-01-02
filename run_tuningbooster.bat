@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Virtual environment Python was not found: .venv\Scripts\pythonw.exe
    pause
    exit /b 1
)
rem pythonw has no console, so this window closes at once and the program stays in front.
start "" ".venv\Scripts\pythonw.exe" -m sqlplanstudio_for_pg
endlocal
