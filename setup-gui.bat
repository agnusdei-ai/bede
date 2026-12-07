@echo off
REM Double-click this to set up Bede with no typing required — it opens a
REM form in your browser instead of a terminal. See docs/PRODUCTION_SETUP.md
REM if you'd rather use the terminal-based setup.sh (needs WSL/Git Bash).
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo.
echo Bede - Setup
echo.

where docker >nul 2>&1
if errorlevel 1 (
  echo Docker is not installed. Get Docker Desktop from https://docker.com/products/docker-desktop
  echo then run this again.
  pause
  exit /b 1
)

docker info >nul 2>&1
if errorlevel 1 (
  echo Docker doesn't seem to be running yet. Open Docker Desktop, wait for it
  echo to finish starting, then run this again.
  pause
  exit /b 1
)

REM Best-effort LAN IP for the "from tablets on your network" message —
REM falls back to blank (no tablet-URL line shown) if this doesn't parse.
set LAN_IP=
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4 Address"') do (
  if not defined LAN_IP set LAN_IP=%%a
)
set LAN_IP=%LAN_IP: =%

echo Preparing the setup wizard (first run only takes a minute)...
docker build -q -t bede-setup-wizard -f scripts\setup_wizard\Dockerfile .
if errorlevel 1 (
  echo Could not build the setup wizard. See the error above.
  pause
  exit /b 1
)

echo Opening the setup wizard in your browser...
start "" cmd /c "timeout /t 2 >nul & start http://localhost:8765"

REM Foreground on purpose — returns once the wizard container exits, which
REM it does itself right after a successful submission.
REM What this computer knows about its network (address, router, DHCP, DNS,
REM domain), for the wizard to prefill and check. Read only; nothing is sent.
set NET_ENV=%TEMP%\bede-network-%RANDOM%.env
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_wizard\detect-network.ps1 > "%NET_ENV%" 2>nul
REM This computer's kind and its AI software, compared with Bede's qualified
REM configurations; without a match setup pauses (no online AI fallback).
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_wizard\detect-ai.ps1 >> "%NET_ENV%" 2>nul
findstr /b /c:"HOST_LAN_IP=" "%NET_ENV%" >nul 2>&1 || echo HOST_LAN_IP=%LAN_IP%>> "%NET_ENV%"
if exist .bede-setup-paused.json echo Setup was paused before. Checking again from where it stopped...
docker run --rm -p 127.0.0.1:8765:8765 --env-file "%NET_ENV%" -v "%cd%":/repo bede-setup-wizard
set WIZARD_ERR=%errorlevel%
del "%NET_ENV%" >nul 2>&1
REM A paused setup ends one of three ways, none an error: kept for later (4),
REM closed after 24 hours with no answer (5), or removed (6).
if "%WIZARD_ERR%"=="4" (
  echo Setup is paused. Nothing was saved or started. Run Bede Setup again any time; it checks again where it stopped.
  pause
  exit /b 4
)
if "%WIZARD_ERR%"=="5" (
  echo Setup was paused for 24 hours with no answer, so it closed. Nothing was saved or started; your place is kept.
  exit /b 5
)
if "%WIZARD_ERR%"=="6" (
  docker image rm bede-setup-wizard >nul 2>&1
  echo Bede setup removed: the paused record and the setup program. Docker, any AI software and this folder were left as they were.
  pause
  exit /b 0
)
REM The setup program's own image is not needed after a final answer.
docker image rm bede-setup-wizard >nul 2>&1
if not "%WIZARD_ERR%"=="0" (
  echo Installation not completed. Consent was not given or setup was cancelled. Nothing was started.
  pause
  exit /b 1
)

if not exist .env (
  echo Setup wasn't completed ^(no configuration was saved^). Run this again when you're ready.
  pause
  exit /b 1
)

echo Configuration saved. Starting Bede - this can take a few minutes the first time...
docker compose up -d --build

echo Waiting for the API to become healthy...
set /a TRIES=0
:healthcheck
curl -skf https://localhost/api/health >nul 2>&1
if not errorlevel 1 goto healthy
set /a TRIES+=1
if %TRIES% geq 45 (
  echo.
  echo Bede startup health verification failed. The instance is NOT ready.
  echo Open Docker Desktop, select the Bede API container, and review Logs.
  echo Do not enter real learner information.
  pause
  exit /b 1
)
timeout /t 2 >nul
goto healthcheck

:healthy
echo.
echo Bede is running!

:done
echo   Open in your browser: https://localhost
if not "%LAN_IP%"=="" (
  echo   From tablets on your network: https://%LAN_IP%
  echo   ^(Run "make caddy-trust" to install the cert on each tablet - no more warnings^)
)
echo.
pause
