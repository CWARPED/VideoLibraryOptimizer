@echo off
REM ==== VideoLibraryOptimizer - lancement portable (zero installation) ====
setlocal
cd /d "%~dp0"

set "PY=runtime\python.exe"
set "VLO_FFMPEG_PATH=%~dp0ffmpeg\bin\ffmpeg.exe"
set "VLO_FFPROBE_PATH=%~dp0ffmpeg\bin\ffprobe.exe"
set "VLO_DB_PATH=%~dp0data\vlo.db"
set "VLO_WORK_DIR=%~dp0work"
set "PYTHONPATH=%~dp0backend"

if not exist "%PY%" (
    echo [VLO] ERREUR : runtime Python introuvable. Paquet incomplet ?
    pause
    exit /b 1
)

REM --- Premier lancement : telecharger ffmpeg (~80 Mo) si absent ---
if not exist "ffmpeg\bin\ffmpeg.exe" (
    echo [VLO] Telechargement de ffmpeg ^(une seule fois^)...
    "%PY%" tools\fetch_ffmpeg.py || ( echo [VLO] Echec du telechargement de ffmpeg. & pause & exit /b 1 )
)

"%PY%" -m vlo.main --open-browser

pause
