FROM pgvector/pgvector:pg16

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    MEDIA_ROOT=/data/media \
    MIGRATIONS_DIR=/app/migrations \
    PGPORT=5432 \
    PGDATABASE=bayhack \
    PGUSER=postgres

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 python3-venv python3-pip \
        ffmpeg supervisor procps util-linux \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/venv

WORKDIR /app
COPY requirements.txt .
RUN /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY entrypoint.sh ./entrypoint.sh
COPY supervisord.conf ./supervisord.conf
COPY tools ./tools
COPY tests ./tests

RUN chmod +x entrypoint.sh \
    && mkdir -p /data/pgdata /data/media /var/log/supervisor \
    && chown -R postgres:postgres /data/pgdata

EXPOSE 8000
VOLUME ["/data"]

HEALTHCHECK --interval=10s --timeout=5s --start-period=40s --retries=12 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

ENTRYPOINT ["/app/entrypoint.sh"]
