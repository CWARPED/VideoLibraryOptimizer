@echo off
REM ==== VideoLibraryOptimizer - lancement simple (double-cliquable) ====
setlocal
cd /d "%~dp0"

set "PYEXE=.venv\Scripts\python.exe"

REM --- Premiere utilisation : creer le venv et installer les dependances ---
if not exist "%PYEXE%" (
    echo [VLO] Premiere installation : creation de l'environnement Python...
    where py >nul 2>nul && ( py -m venv .venv ) || ( python -m venv .venv )
    if not exist "%PYEXE%" (
        echo [VLO] ERREUR : Python introuvable. Installez Python 3.11+ depuis python.org.
        pause
        exit /b 1
    )
    echo [VLO] Installation des dependances ^(peut prendre une minute^)...
    "%PYEXE%" -m pip install --upgrade pip
    "%PYEXE%" -m pip install -e .
)

REM --- Lancement (verification ffmpeg + ouverture du navigateur : vlo.main) ---
"%PYEXE%" -m vlo.main --open-browser

pause
