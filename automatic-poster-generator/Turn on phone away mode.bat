@echo off
title Golden Era Posters - phone away mode
echo.
echo  This gives the app a secure address for your phone, using the free Tailscale app,
echo  so the phone can keep working when this laptop is off.
echo  Run it once, after Tailscale is installed and signed in (see README, "Phone away mode").
echo.
set "TS=tailscale"
where tailscale >nul 2>nul || set "TS=C:\Program Files\Tailscale\tailscale.exe"
if not "%TS%"=="tailscale" if not exist "%TS%" goto notinstalled

"%TS%" serve --bg 8765
if errorlevel 1 goto failed
echo.
echo  Done. The secure address is shown below and in the app: Settings - "Use the phone when the laptop is off".
echo.
"%TS%" serve status
echo.
pause
exit /b 0

:notinstalled
echo  Tailscale is not installed yet. Get the free app from https://tailscale.com/download/windows ,
echo  sign in, then run this file again.
echo.
pause
exit /b 1

:failed
echo.
echo  That did not work. If Tailscale showed a web link about HTTPS certificates, open it,
echo  turn HTTPS on, then run this file again. Also check Tailscale is signed in (its icon near the clock).
echo.
pause
exit /b 1
