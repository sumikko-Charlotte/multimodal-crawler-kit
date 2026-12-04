@echo off
setlocal
REM ============================================================
REM  Set up MediaCrawler under domestic\MediaCrawler
REM    1) clone the official repository and check out the tested commit
REM    2) create a virtual environment
REM    3) install dependencies
REM  Run once. Needs Git for Windows and Python 3.10+ in PATH.
REM ============================================================

set "HERE=%~dp0"
set "MC=%HERE%MediaCrawler"
set "COMMIT=6b1f1693af27026be53044c6f091859c158e7c7b"

where git >nul 2>&1
if errorlevel 1 (
  echo [ERROR] git not found. Install Git for Windows: https://git-scm.com/download/win
  pause
  exit /b 1
)
where python >nul 2>&1
if errorlevel 1 (
  echo [ERROR] python not found. Install Python 3.10 or newer and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

if exist "%MC%\.git" (
  echo [1/3] MediaCrawler already cloned, skipping.
) else (
  echo [1/3] Cloning MediaCrawler ...
  git clone https://github.com/NanmiCoder/MediaCrawler.git "%MC%"
  if errorlevel 1 (
    echo [ERROR] Clone failed. Check your network / proxy and run this script again.
    pause
    exit /b 1
  )
)
git -C "%MC%" checkout %COMMIT%
if errorlevel 1 (
  echo [ERROR] Checkout %COMMIT% failed.
  pause
  exit /b 1
)

echo [2/3] Creating virtual environment ...
python -m venv "%MC%\.venv_mc"
if errorlevel 1 (
  echo [ERROR] Creating the virtual environment failed.
  pause
  exit /b 1
)

echo [3/3] Installing dependencies, this takes a few minutes ...
"%MC%\.venv_mc\Scripts\python.exe" -m pip install -U pip
"%MC%\.venv_mc\Scripts\python.exe" -m pip install -r "%MC%\requirements.txt"
if errorlevel 1 (
  echo [ERROR] Installing dependencies failed. See mediacrawler_tested_versions.txt for working versions.
  pause
  exit /b 1
)

echo.
echo Done. Next steps:
echo   1. run ..\..\start_edge_debug.bat   and log in to Weibo / Xiaohongshu
echo   2. run_mediacrawler.bat xhs "keyword1,keyword2"
pause
