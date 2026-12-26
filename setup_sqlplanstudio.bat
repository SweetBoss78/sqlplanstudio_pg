@echo off
setlocal
cd /d "%~dp0"
rem Creates or repairs .venv, for a new PC or a changed Python installation.
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul && goto install
)
py -3.14 -m venv --clear .venv || python -m venv --clear .venv
if errorlevel 1 (
    echo Python 3.14 was not found. Install it from https://www.python.org and try again.
    pause
    exit /b 1
)
:install
".venv\Scripts\python.exe" -m pip install -r sqlplanstudio_for_pg\requirements.txt -r packaging\requirements-build.txt
if errorlevel 1 (
    echo Package installation failed.
    pause
    exit /b 1
)
echo Setup finished. Start the program with run_sqlplanstudio.bat.
endlocal
