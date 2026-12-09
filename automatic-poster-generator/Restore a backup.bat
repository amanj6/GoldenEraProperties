@echo off
title Golden Era Posters - restore a backup
cd /d "%~dp0"
if "%~1"=="" (
  echo To restore: first CLOSE the Golden Era Posters window,
  echo then drag a backup .zip file onto this "Restore a backup" file.
  echo Automatic backups are in the "data\backups" folder.
  pause
  exit /b 1
)
echo This will replace the app's current posts and pictures with the backup:
echo   %~1
echo Your current data is NOT deleted: it is moved to a "data_before_restore_..." folder.
echo Make sure the Golden Era Posters window is closed.
choice /M "Restore now"
if errorlevel 2 exit /b 0
".venv\Scripts\python.exe" -m app.backup restore "%~1"
pause
