#!/bin/sh
# Run VLO as PUID:PGID (default 1000:1000) so replaced files keep the owner of
# the library, like the linuxserver.io images. Started with `--user`: run as is.
set -e
if [ "$(id -u)" != "0" ]; then
    exec "$@"
fi
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
if [ "$PUID" = "0" ]; then
    exec "$@"
fi
chown "$PUID:$PGID" /config /work 2>/dev/null || true
[ -f "$VLO_DB_PATH" ] && chown "$PUID:$PGID" "$VLO_DB_PATH"* 2>/dev/null || true
export HOME=/config
exec gosu "$PUID:$PGID" "$@"
