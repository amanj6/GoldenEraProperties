@echo off
title Golden Era Posters - keep this window open
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The app is not set up yet. Please run "Setup (run once).bat" first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m app.run
echo.
echo The app has stopped. If this was unexpected, close this window and start it again.
pause
