@echo off
rem Runs pdf2rows inside the private environment made by setup.bat.
rem Works from any folder; relative file names and the profiles folder are taken from the folder you run it in.
rem Example:  pdf2rows.bat "5. Functions.pdf"
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Run setup.bat first.
  exit /b 1
)
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
"%~dp0.venv\Scripts\python.exe" -m pdf2rows %*
