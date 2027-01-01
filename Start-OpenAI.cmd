@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto setup
".venv\Scripts\python.exe" -B check_install.py --cloud
if errorlevel 1 goto setup
".venv\Scripts\python.exe" -B start_openai.py
if errorlevel 1 pause
exit /b
:setup
echo Run Setup.cmd first. Keep the complete extracted folder together.
pause
exit /b 1
