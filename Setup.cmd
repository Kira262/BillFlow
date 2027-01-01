@echo off
setlocal
cd /d "%~dp0"
echo BillFlow Local - first-time setup
echo This creates .venv in the extracted project folder.
if exist ".venv\Scripts\python.exe" goto packages
where py >nul 2>&1
if errorlevel 1 goto python
py -3 -m venv .venv
if not errorlevel 1 goto packages
:python
python -m venv .venv
if errorlevel 1 goto fail
:packages
".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3,10) else 1)"
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -B check_install.py
if not errorlevel 1 goto ready
if not errorlevel 2 goto fail
where winget >nul 2>&1
if errorlevel 1 goto manual
choice /C YN /M "Install Tesseract OCR using Windows Package Manager"
if errorlevel 2 goto manual
winget install --exact --id tesseract-ocr.tesseract --source winget
".venv\Scripts\python.exe" -B check_install.py
if errorlevel 1 goto manual
:ready
echo Ready. Open Start.cmd to run BillFlow.
pause
exit /b 0
:manual
echo For local OCR, install Tesseract 5 with English, then reopen Setup.cmd.
echo For OpenAI OCR only, open Start-OpenAI.cmd. See README.md.
pause
exit /b 1
:fail
echo Setup stopped. Check the message above. Use 64-bit Python 3.11 or 3.12 and an internet connection for setup.
pause
exit /b 1
