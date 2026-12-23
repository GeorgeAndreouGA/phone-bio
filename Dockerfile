# syntax=docker/dockerfile:1
# Ubuntu LTS, pinned by digest; Dependabot proposes updates. Same Dockerfile on x86-64 and arm64.
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS base
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 \
 && rm -rf /var/lib/apt/lists/*

FROM base AS build
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3-venv ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN python3 -m venv /venv \
 && /venv/bin/pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/requirements.txt \
 && /venv/bin/pip uninstall -y pip

FROM base
# Pango and HarfBuzz are what WeasyPrint needs to draw the PDF.
RUN apt-get update \
 && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin app \
 && install -d -o 10001 -g 10001 -m 0700 /data \
 && find / -xdev -perm /6000 -type f -exec chmod a-s {} +

COPY --from=build /venv /venv
WORKDIR /srv
# Code belongs to root: the app can read it and cannot change it.
COPY --chown=root:app app ./app
COPY --chown=root:app gunicorn.conf.py ./
RUN chgrp app /srv && chmod -R u=rX,g=rX,o= /srv

ENV PATH=/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LANG=C.UTF-8 \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/.cache

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD ["python", "-m", "app.healthcheck"]
CMD ["gunicorn", "--config", "/srv/gunicorn.conf.py", "app.wsgi:application"]
