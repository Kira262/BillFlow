@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  echo Drag a reference CSV onto Check-CSV.cmd. Running the fictional example now.
  set "source=%~dp0samples\reference-34.csv"
) else (
  set "source=%~f1"
)
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -B check_csv.py "%source%"
) else (
  where py >nul 2>&1
  if errorlevel 1 (python -B check_csv.py "%source%") else (py -3 -B check_csv.py "%source%")
)
pause
