@echo off
setlocal
cd /d "%~dp0"

rem 1. Environnement Python : .venv du projet, puis celui du dossier parent.
set "PYTHON="
if exist ".venv\Scripts\python.exe" set "PYTHON=%CD%\.venv\Scripts\python.exe"
if not defined PYTHON if exist "..\.venv\Scripts\python.exe" set "PYTHON=%CD%\..\.venv\Scripts\python.exe"
if not defined PYTHON (
    echo ERREUR : aucun environnement .venv trouve ici ni dans le dossier parent.
    echo Creer-le avec : py -3.12 -m venv .venv   puis installer les dependances ^(README.md^).
    pause
    exit /b 1
)

"%PYTHON%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)"
if errorlevel 1 (
    echo ERREUR : VoiceScope est teste avec Python 3.12. Recreer .venv avec : py -3.12 -m venv .venv
    pause
    exit /b 1
)

rem 2. Interface : reconstruite si npm et node_modules sont presents, sinon build livre.
where npm.cmd >nul 2>nul
if errorlevel 1 goto :prebuilt
if not exist "frontend\node_modules" goto :prebuilt
echo Construction de l'interface VoiceScope...
call npm.cmd --prefix frontend run build
if errorlevel 1 (
    echo ERREUR : la construction de l'interface a echoue. Lire la sortie npm ci-dessus.
    pause
    exit /b 1
)
goto :serve

:prebuilt
if not exist "frontend\dist\index.html" (
    echo ERREUR : interface absente. Installer Node.js puis executer : cd frontend ^&^& npm ci ^&^& npm run build
    pause
    exit /b 1
)
echo npm ou node_modules absent : utilisation de l'interface deja construite ^(frontend\dist^).

:serve
echo.
echo Ouvrir http://localhost:8000 : l'interface repond tout de suite.
echo Les modeles se prechauffent en arriere-plan ; attendre la ligne MODEL_STARTUP ... ready=True.
echo Les problemes de modeles apparaissent ici sous la forme DEMO BLOCKED OR DEGRADED.
echo Ctrl+C pour arreter le serveur.
echo.
"%PYTHON%" -m uvicorn server:app --host 127.0.0.1 --port 8000
if errorlevel 1 (
    echo ERREUR : le serveur VoiceScope s'est arrete. Lire l'erreur ci-dessus.
    pause
    exit /b 1
)

pause
