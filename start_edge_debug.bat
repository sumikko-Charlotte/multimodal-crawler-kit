@echo off
setlocal
REM ============================================================
REM  Start Edge with remote debugging port 9222 using an isolated
REM  profile that reuses your existing Edge login state.
REM  Required by MediaCrawler (Weibo / Xiaohongshu).
REM  Run this once per working session, before crawling.
REM
REM  Usage:  start_edge_debug.bat [profile-name]
REM    profile-name : folder name of your Edge profile, default "Default".
REM                   Open edge://version in Edge and look at "Profile Path".
REM                   If it ends with "Profile 1", run:  start_edge_debug.bat "Profile 1"
REM
REM  Why an isolated profile: recent Edge versions refuse to open the
REM  debugging port on the default user data directory.
REM ============================================================

set "PROFILE=%~1"
if "%PROFILE%"=="" set "PROFILE=Default"

set "SRC=%LOCALAPPDATA%\Microsoft\Edge\User Data"
set "DST=%USERPROFILE%\edge_debug_profile"
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"

if not exist "%EDGE%" (
  echo [ERROR] msedge.exe not found. Please install Microsoft Edge.
  pause
  exit /b 1
)
if not exist "%SRC%\%PROFILE%\Network\Cookies" (
  echo [ERROR] Profile "%PROFILE%" not found under "%SRC%".
  echo         Open edge://version in Edge, check "Profile Path", then run e.g.:
  echo         start_edge_debug.bat "Profile 1"
  pause
  exit /b 1
)

echo [1/3] Closing all Edge processes...
taskkill /F /IM msedge.exe /T >nul 2>&1
timeout /t 3 /nobreak >nul

echo [2/3] Copying login data (Local State / Cookies / Preferences / Local Storage)...
if not exist "%DST%\Default\Network" mkdir "%DST%\Default\Network"
copy /Y "%SRC%\Local State" "%DST%\Local State" >nul
copy /Y "%SRC%\%PROFILE%\Network\Cookies" "%DST%\Default\Network\Cookies" >nul
copy /Y "%SRC%\%PROFILE%\Preferences" "%DST%\Default\Preferences" >nul
xcopy /Y /S /I /Q "%SRC%\%PROFILE%\Local Storage" "%DST%\Default\Local Storage" >nul 2>&1

echo [3/3] Starting Edge with --remote-debugging-port=9222 ...
start "" "%EDGE%" --user-data-dir="%DST%" --remote-debugging-port=9222 --no-first-run --no-default-browser-check https://weibo.com https://www.xiaohongshu.com edge://version
timeout /t 10 /nobreak >nul

echo.
echo Done. In the Edge window that just opened:
echo   1. Make sure Weibo and Xiaohongshu are logged in.
echo      Xiaohongshu usually asks to scan the QR code once; after that it stays logged in.
echo   2. Keep this Edge window open while crawling.
echo Then run:  python check_login.py
pause
