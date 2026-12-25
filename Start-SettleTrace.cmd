@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python app.py --demo --open-browser
) else (
  py -3 app.py --demo --open-browser
)
if errorlevel 1 pause
