#!/usr/bin/env bash
# ==== VideoLibraryOptimizer - lancement simple (Linux / macOS) ====
# Usage : ./start.sh   (crée l'environnement Python au premier lancement)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

PY=".venv/bin/python"

if [ ! -x "$PY" ]; then
    echo "[VLO] Première installation : création de l'environnement Python..."
    if ! command -v python3 >/dev/null; then
        echo "[VLO] ERREUR : python3 introuvable (Python 3.11+ requis)." >&2
        exit 1
    fi
    python3 -m venv .venv
    echo "[VLO] Installation des dépendances (peut prendre une minute)..."
    "$PY" -m pip install --upgrade pip >/dev/null
    "$PY" -m pip install -e .
fi

exec "$PY" -m vlo.main --open-browser "$@"
