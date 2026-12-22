#!/usr/bin/env bash
# ==== VideoLibraryOptimizer : démarrage automatique (Linux, systemd) ====
# Installe un service utilisateur qui démarre VLO avec le PC (même sans
# ouvrir de session) et le relance s'il plante ou ne répond plus.
#
#   packaging/linux/install-service.sh            installer / mettre à jour
#   packaging/linux/install-service.sh --remove   désinstaller
#
# Réglages (port, accès réseau...) : ~/.config/vlo/vlo.env, puis
#   systemctl --user restart vlo
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
ENV_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/vlo/vlo.env"
UNIT="$UNIT_DIR/vlo.service"

if [ "${1:-}" = "--remove" ]; then
    systemctl --user disable --now vlo.service 2>/dev/null || true
    rm -f "$UNIT"
    systemctl --user daemon-reload
    echo "[VLO] Service supprimé (réglages conservés dans $ENV_FILE)."
    exit 0
fi

# Depuis le dépôt : son environnement .venv. Installé avec pipx/pip : la
# commande `vlo` (le script peut alors être lancé seul, sans le dépôt).
PY="$ROOT/.venv/bin/python"
if [ -x "$PY" ]; then
    EXEC="$PY -m vlo.main --supervise"
    WORKDIR="$ROOT"
elif command -v vlo >/dev/null; then
    EXEC="$(command -v vlo) --supervise"
    WORKDIR="$HOME"
else
    echo "[VLO] Ni environnement .venv (lance ./start.sh une fois) ni commande 'vlo' (pipx install videolibraryoptimizer)." >&2
    exit 1
fi

mkdir -p "$UNIT_DIR" "$(dirname "$ENV_FILE")"
if [ ! -f "$ENV_FILE" ]; then
    cat > "$ENV_FILE" <<'EOF'
# Réglages de VideoLibraryOptimizer (variables VLO_*), lus au démarrage du service.
# 0.0.0.0 = accessible depuis les autres appareils du réseau (mot de passe demandé).
# 127.0.0.1 = uniquement depuis ce PC.
VLO_HOST=0.0.0.0
VLO_PORT=8077
EOF
    echo "[VLO] Réglages créés : $ENV_FILE"
fi

cat > "$UNIT" <<EOF
[Unit]
Description=VideoLibraryOptimizer
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$WORKDIR
EnvironmentFile=-$ENV_FILE
# --supervise : relance le serveur s'il plante ou ne répond plus.
ExecStart=$EXEC
# Filet de sécurité si le superviseur lui-même s'arrête anormalement.
Restart=on-failure
RestartSec=10
# Arrêt propre : le serveur et ffmpeg reçoivent SIGTERM, puis SIGKILL après 30 s.
KillMode=control-group
TimeoutStopSec=30
# Encodage en tâche de fond : le PC reste réactif pour le reste.
Nice=10
IOSchedulingClass=idle

[Install]
WantedBy=default.target
EOF

# Démarrer avec le PC même sans session ouverte.
if [ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]; then
    loginctl enable-linger "$USER" 2>/dev/null \
        || echo "[VLO] Note : 'loginctl enable-linger $USER' a échoué ; VLO démarrera à l'ouverture de session."
fi

systemctl --user daemon-reload
systemctl --user enable vlo.service >/dev/null
systemctl --user restart vlo.service
sleep 3
systemctl --user --no-pager --lines=0 status vlo.service | head -3
# shellcheck disable=SC1090
PORT="$(. "$ENV_FILE"; echo "${VLO_PORT:-8077}")"
echo "[VLO] Installé. Interface : http://localhost:$PORT"
echo "[VLO] Journal : journalctl --user -u vlo -f"
