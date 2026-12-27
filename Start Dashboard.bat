@echo off
title ApplyMate
cd /d "%~dp0"

rem The Python environment lives in a short folder outside the project, so it
rem works however deep this folder is (Windows limits path length) and
rem survives moving the project.
set "VENV=%USERPROFILE%\.jobbot\venv"
set "PY=%VENV%\Scripts\python.exe"

if not exist "%PY%" (
  echo First run: setting things up. This takes a few minutes, once.
  echo.
  if not exist "%USERPROFILE%\.jobbot" mkdir "%USERPROFILE%\.jobbot"
  python -m venv "%VENV%"
  if errorlevel 1 (
    echo.
    echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during installation. Then run this again.
    pause
    exit /b 1
  )
  "%PY%" -m pip install --disable-pip-version-check -q -r requirements.txt
  if errorlevel 1 (
    echo Installing packages failed. See the message above.
    pause
    exit /b 1
  )
  "%PY%" -m playwright install chromium
)

rem Picks up packages added by updates; takes a second when nothing changed.
"%PY%" -m pip install --disable-pip-version-check -q -r requirements.txt

echo.
echo Dashboard is opening in your browser: http://127.0.0.1:8765
echo Keep this window open while you use it. Close it to stop everything.
echo.
"%PY%" main.py dashboard
pause
