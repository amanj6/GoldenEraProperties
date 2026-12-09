@echo off
title Golden Era Posters - allow phone access
rem Needs administrator rights: ask Windows for them if we do not have them.
net session >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
echo Allowing phones on the HOME Wi-Fi (private network) to open Golden Era Posters (port 8765)...
netsh advfirewall firewall delete rule name="Golden Era Posters" >nul 2>&1
netsh advfirewall firewall add rule name="Golden Era Posters" dir=in action=allow protocol=TCP localport=8765 profile=private
if errorlevel 1 (
  echo Could not add the rule. Please ask your family helper.
  pause
  exit /b 1
)
echo.
echo Done. This only works when Windows treats your Wi-Fi as a PRIVATE network:
echo Settings ^> Network ^& internet ^> Wi-Fi ^> (your network) ^> Network profile type ^> Private.
echo Public networks (cafes, hotels) stay blocked on purpose.
echo.
echo To undo later:  netsh advfirewall firewall delete rule name="Golden Era Posters"
pause
