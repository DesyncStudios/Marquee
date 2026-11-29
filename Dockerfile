FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONHASHSEED=random \
    PIP_NO_CACHE_DIR=1 \
    CONFIG_DIR=/config \
    WEB_HOST=0.0.0.0 \
    WEB_PORT=8099

WORKDIR /app

# DejaVu font for the Pillow-rendered storage bar PNGs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

# requirements.lock pins the exact versions the test suite last ran against,
# so a rebuild never silently picks up a new major release. Refresh it with
# `pip freeze > requirements.lock` from a tested image.
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock

# ---------------------------------------------------------------------------
# Everything above stays byte-for-byte the same so rebuilds reuse the cached
# layers. Below: the app, and the parts that make it work on any NAS.
# ---------------------------------------------------------------------------

# The release, for the image's labels: docker build --build-arg MARQUEE_VERSION=1.0.0 .
# (CI's metadata step sets the same label from the git tag, which wins.)
ARG MARQUEE_VERSION=dev
LABEL org.opencontainers.image.version="${MARQUEE_VERSION}" \
      org.opencontainers.image.title="Marquee" \
      org.opencontainers.image.description="A live admin console and Discord bot for your Jellyfin server." \
      org.opencontainers.image.vendor="Desync Studios" \
      org.opencontainers.image.authors="Desync Studios" \
      org.opencontainers.image.licenses="LicenseRef-PolyForm-Strict-1.0.0"

# Marquee runs as PUID:PGID (Unraid 99:100, Synology your user's numbers,
# TrueNAS 568:568); the entrypoint makes /config theirs. HOME points somewhere
# writable for libraries that want one.
ENV PUID=1000 \
    PGID=1000 \
    HOME=/config

COPY docker/entrypoint.sh /usr/local/bin/marquee-entrypoint
COPY app ./app
COPY LICENSE THIRD-PARTY-NOTICES.md ./
RUN sed -i 's/\r$//' /usr/local/bin/marquee-entrypoint \
 && chmod 0755 /usr/local/bin/marquee-entrypoint \
 && mkdir -p /config /media \
 && chown 1000:1000 /config

# /config holds the database, backups and uploads. Mount a folder or volume
# here; without one, Docker keeps an anonymous volume so nothing lands in the
# container itself.
VOLUME ["/config"]
EXPOSE 8099

# Answers locally without calling Jellyfin or Discord, so a slow Jellyfin can't
# mark Marquee unhealthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD ["python", "-c", "import os,sys,urllib.request as u; p=os.environ.get('WEB_PORT') or '8099'; sys.exit(0 if u.urlopen('http://127.0.0.1:'+p+'/api/healthz', timeout=4).status == 200 else 1)"]

ENTRYPOINT ["marquee-entrypoint"]
CMD ["python", "-m", "app.main"]
