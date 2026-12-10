@echo off
rem pdf2rows setup: creates a private Python environment (.venv) in this folder and installs what is needed.
rem Run once by double-clicking, or from this folder:  setup.bat
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python was not found. Install Python 3.10 or newer from https://www.python.org/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating .venv ...
  python -m venv .venv
  if errorlevel 1 ( echo [ERROR] could not create .venv & pause & exit /b 1 )
)

echo Installing packages ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 ( echo [ERROR] package install failed & pause & exit /b 1 )

echo Running self-test ...
".venv\Scripts\python.exe" -m pytest -q
if errorlevel 1 ( echo [WARNING] some tests failed - see above & pause & exit /b 1 )

where ollama >nul 2>nul
if errorlevel 1 (
  echo [NOTE] Ollama was not found on PATH. It is needed only for the translate/compare steps: https://ollama.com/
) else (
  echo Ollama found.
)

echo.
echo Setup finished. Use pdf2rows.bat instead of "python -m pdf2rows", for example:
echo   pdf2rows.bat profile list
pause
