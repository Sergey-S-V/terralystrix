@echo off
chcp 65001 >nul
set "TASK_PYTHON=%~dp0..\backend\.venv\Scripts\python.exe"
if not exist "%TASK_PYTHON%" (
  echo Project Python not found: backend\.venv. See docs/BROWSER_COLLECTION.md.
  pause
  exit /b 1
)
"%TASK_PYTHON%" "%~dp0local_browser_worker.py" %*
set "TASK_EXIT=%ERRORLEVEL%"
echo.
echo Collector stopped. Any error is shown above.
pause
exit /b %TASK_EXIT%
