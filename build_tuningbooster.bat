@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Python virtual environment not found.
    exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm TuningBooster.spec
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" packaging\verify_sqlplanstudio_distribution.py --zip
if errorlevel 1 exit /b 1
echo Distribution ready in the dist folder.
endlocal
