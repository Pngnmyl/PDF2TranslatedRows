@echo off
rem Opens the pdf2rows window. Run setup.bat first.
rem Profiles and relative paths are taken from this folder.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
start "" ".venv\Scripts\pythonw.exe" -m pdf2rows.gui
