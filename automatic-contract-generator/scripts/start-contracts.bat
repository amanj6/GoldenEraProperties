@echo off
rem Start the contract generator on this Windows computer. Keep this window open while using it.
rem Settings come from the .env file next to this folder. Stop with Ctrl+C or by closing the window.
cd /d "%~dp0..\backend"
title Golden Era Contracts
"..\.venv\Scripts\python.exe" -m app.cli serve
if errorlevel 1 (
  echo.
  echo The app stopped. Read the message above; see docs\WINDOWS.md.
  pause
)
