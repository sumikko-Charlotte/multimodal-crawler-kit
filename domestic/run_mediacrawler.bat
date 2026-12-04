@echo off
setlocal
REM ============================================================
REM  Crawl Weibo / Xiaohongshu with MediaCrawler.
REM  Collects posts, comments, images and videos in one run.
REM
REM  Prerequisite: Edge started by start_edge_debug.bat is still open
REM  and logged in (port 9222), and setup_mediacrawler.bat has been run.
REM
REM  Usage:
REM    run_mediacrawler.bat wb  "keyword1,keyword2" [max_notes]
REM    run_mediacrawler.bat xhs "keyword1,keyword2" [max_notes]
REM
REM    platform   wb = Weibo, xhs = Xiaohongshu
REM    keywords   comma separated, English commas; a keyword may contain spaces
REM    max_notes  max posts per keyword, default 20. Keep it small (<= 30):
REM               deep paging on Weibo triggers anti-crawl redirects.
REM               Use more keywords rather than a larger page count.
REM
REM  Preview the command without running:  set DRY_RUN=1  then run this script.
REM
REM  Notes: keywords must not end with a pure number (it would be read as max_notes).
REM         This script works the same from cmd, PowerShell or a double click.
REM ============================================================

set "PLATFORM=%~1"
set "PREV="
set "LAST="
shift

:collect
if "%~1"=="" goto :collected
if defined LAST (
  if defined PREV (set "PREV=%PREV%,%LAST%") else (set "PREV=%LAST%")
)
set "LAST=%~1"
shift
goto :collect

:collected
if not defined LAST (
  echo Usage: run_mediacrawler.bat wb^|xhs "keyword1,keyword2" [max_notes]
  echo Example: run_mediacrawler.bat xhs "fake charity video,staged video" 20
  pause
  exit /b 1
)
REM PowerShell may split "a,b" into separate arguments; re-join everything with commas.
set "KEYWORDS=%LAST%"
if defined PREV set "KEYWORDS=%PREV%,%LAST%"
REM If the last token is a pure number, treat it as max_notes.
set "MAXN=20"
set "ISNUM=1"
for /f "delims=0123456789" %%c in ("%LAST%") do set "ISNUM=0"
if "%ISNUM%"=="1" if defined PREV (set "KEYWORDS=%PREV%" & set "MAXN=%LAST%")
if "%PLATFORM%"=="" set "PLATFORM=xhs"

set "HERE=%~dp0"
set "PY=%HERE%MediaCrawler\.venv_mc\Scripts\python.exe"
set "MC=%HERE%MediaCrawler\main.py"
if not exist "%PY%" (
  echo [ERROR] MediaCrawler is not set up. Run setup_mediacrawler.bat first.
  pause
  exit /b 1
)

echo [INFO] platform=%PLATFORM%  keywords=%KEYWORDS%  max_notes=%MAXN%
echo [INFO] Edge must be running with --remote-debugging-port=9222 (start_edge_debug.bat)

if "%DRY_RUN%"=="1" (
  echo [DRY RUN] "%PY%" "%MC%" --platform %PLATFORM% --type search --lt cookie --keywords "%KEYWORDS%" --get_media true --crawler_max_notes_count %MAXN%
  exit /b 0
)

"%PY%" "%MC%" --platform %PLATFORM% --type search --lt cookie --keywords "%KEYWORDS%" --get_media true --crawler_max_notes_count %MAXN%

echo.
echo Done. Output:
echo   Weibo        MediaCrawler\data\weibo\jsonl\   media in MediaCrawler\data\wb\media
echo   Xiaohongshu  MediaCrawler\data\xhs\jsonl\     media in MediaCrawler\data\xhs\media
echo Next: python build_cn_delivery.py --event-dir ... --mc-data "%HERE%MediaCrawler\data" ...
pause
