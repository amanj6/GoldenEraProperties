@echo off
title Golden Era Posters - setup
cd /d "%~dp0"
echo ============================================================
echo  Golden Era Posters - one-time setup
echo  This needs the internet for a few minutes. Nothing is paid.
echo ============================================================
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto nopython

echo Step 1 of 3: making a private Python folder for the app...
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv
  if errorlevel 1 goto failed
)

echo Step 2 of 3: installing the free parts the app needs...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed

echo Step 3 of 3: putting a "Golden Era Posters" icon on the desktop...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Golden Era Posters.lnk');" ^
  "$s.TargetPath='%~dp0Start Golden Era Posters.bat'; $s.WorkingDirectory='%~dp0';" ^
  "$s.IconLocation='%~dp0static\img\favicon.ico'; $s.WindowStyle=7; $s.Save()"

echo.
echo ============================================================
echo  All done. Double-click "Golden Era Posters" on the desktop.
echo  To use the phone too, run "allow-phone-access.bat" once.
echo ============================================================
pause
exit /b 0

:nopython
echo Python 3.10 or newer is not installed.
echo 1. Open https://www.python.org/downloads/windows/ and download the latest Python 3.
echo 2. In the installer, TICK "Add python.exe to PATH", then press "Install Now".
echo 3. Run this setup file again.
pause
exit /b 1

:failed
echo.
echo Setup did not finish. Check the internet connection and run this file again.
echo If it still fails, send a photo of this window to your family helper.
pause
exit /b 1
