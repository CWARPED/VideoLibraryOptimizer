# VideoLibraryOptimizer — image with Python and a full ffmpeg (x265 + SVT-AV1).
#   docker run -d -p 8077:8077 -v vlo-config:/config -v /chemin/Films:/media/Films ghcr.io/cwarped/videolibraryoptimizer:0.2.0-rc1
FROM python:3.13-slim-trixie

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg gosu \
    && rm -rf /var/lib/apt/lists/* \
    && ffmpeg -hide_banner -encoders | grep -q libx265 \
    && ffmpeg -hide_banner -encoders | grep -q libsvtav1

WORKDIR /app
COPY pyproject.toml setup.py MANIFEST.in README.md LICENSE ./
COPY backend ./backend
COPY frontend ./frontend
RUN pip install --no-cache-dir . && rm -rf build backend/*.egg-info

COPY packaging/docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && mkdir -p /config /work

# /config = database (keep it), /work = temporary encode files (fast local disk).
ENV VLO_HOST=0.0.0.0 \
    VLO_PORT=8077 \
    VLO_DB_PATH=/config/vlo.db \
    VLO_WORK_DIR=/work \
    PYTHONUNBUFFERED=1
VOLUME ["/config", "/work"]
EXPOSE 8077
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('VLO_PORT','8077'), timeout=4)"

ENTRYPOINT ["/entrypoint.sh"]
CMD ["vlo"]
