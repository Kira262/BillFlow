@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (echo Run Setup.cmd first.) else (".venv\Scripts\python.exe" -B benchmark.py)
pause
