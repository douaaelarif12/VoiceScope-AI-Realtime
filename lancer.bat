@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=%CD%\.venv\Scripts\python.exe"

where npm.cmd >nul 2>nul
if errorlevel 1 (
    echo ERROR: npm is not installed or is not on PATH. Install Node.js LTS, then retry.
    pause
    exit /b 1
)

"%PYTHON%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)"
if errorlevel 1 (
    echo ERROR: VoiceScope requires the tested Python 3.12 environment. Activate or recreate .venv.
    pause
    exit /b 1
)

echo Building the VoiceScope frontend...
call npm.cmd --prefix frontend run build
if errorlevel 1 (
    echo ERROR: Frontend build failed. Read the npm output above.
    pause
    exit /b 1
)

if not defined LOCALAPPDATA (
    echo ERROR: LOCALAPPDATA is not defined; cannot locate the verified YAMNet cache.
    pause
    exit /b 1
)
set "TFHUB_CACHE_DIR=%LOCALAPPDATA%\VoiceScope\tfhub-cache"
if not exist "%TFHUB_CACHE_DIR%" mkdir "%TFHUB_CACHE_DIR%"
if errorlevel 1 (
    echo ERROR: Could not create the YAMNet cache at "%TFHUB_CACHE_DIR%".
    pause
    exit /b 1
)

echo.
echo VoiceScope frontend built and served by the backend.
echo YAMNet cache: %TFHUB_CACHE_DIR%
echo Open http://localhost:8000 after model startup completes.
echo Model failures are printed as DEMO BLOCKED OR DEGRADED in this window.
echo Press Ctrl+C here to stop the backend.
echo.
"%PYTHON%" -m uvicorn server:app --host 127.0.0.1 --port 8000
if errorlevel 1 (
    echo ERROR: VoiceScope backend exited. Read the startup error above.
    pause
    exit /b 1
)

pause
