@echo off
REM Double-click this if you cannot sign in to Bede.
setlocal
cd /d "%~dp0"
docker info >nul 2>&1
if errorlevel 1 (
  echo Docker is not running. Open Docker Desktop, wait until it has started, then try again.
  pause
  exit /b 1
)
if "%~1"=="--first-time" goto first
echo This lets the grown-up in charge of Bede choose a new PIN and sign-in.
set ANSWER=
set /p ANSWER=Is that you? Type yes and press Enter: 
if /i not "%ANSWER%"=="yes" (
  echo Nothing was changed.
  pause
  exit /b 0
)
:first
set FLAG=
if "%~1"=="--first-time" set FLAG=--if-needed
set URL=
for /f "delims=" %%u in ('docker compose exec -T api python -m scripts.adult_enrol_link %FLAG% 2^>nul ^| findstr /c:"/adult-enroll#"') do set "URL=%%u"
if defined URL (
  echo Opening the sign-in page in your browser. It works once, for 30 minutes.
  start "" "%URL%"
) else (
  if "%~1"=="" echo Bede is not running yet. Start Bede, wait a minute, then try again.
)
if "%~1"=="" pause
