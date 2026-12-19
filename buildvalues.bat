@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\ok (
    python -m venv .venv || goto :fail
    .venv\Scripts\python -m pip install -r src\requirements.txt || goto :fail
    type nul > .venv\ok
)
if "%~1"=="" (
    .venv\Scripts\python src\update_roblox_values.py --guided
) else (
    .venv\Scripts\python src\update_roblox_values.py %*
)
if errorlevel 1 goto :fail
pause
exit /b 0
:fail
echo Build failed.
pause
exit /b 1
