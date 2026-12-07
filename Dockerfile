FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv
FROM python:3.14-slim-bookworm@sha256:e60ad028afdcdd14772a3d46decf0eaf616720f9102aeb4397a2045ff6718c3d AS base

FROM base AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    PATH=/opt/venv/bin:$PATH \
    DJANGO_SETTINGS_MODULE=photoblog.container_settings \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends gettext libmagic1 \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups
COPY LICENSE manage.py ./
COPY font/ font/
COPY photoblog/ photoblog/
COPY posts/ posts/
RUN DJANGO_SECRET_KEY=asset-build-only python manage.py compilemessages \
    && DJANGO_SECRET_KEY=asset-build-only python manage.py collectstatic --noinput

FROM base
LABEL org.opencontainers.image.source="https://github.com/nijel/photoblog"
ENV PATH=/opt/venv/bin:$PATH \
    DJANGO_SETTINGS_MODULE=photoblog.container_settings \
    GRANIAN_BLOCKING_THREADS=4 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl libmagic1 tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 django \
    && useradd --system --uid 10001 --gid django --no-create-home django \
    && install -d -o django -g django /data /data/media
COPY --from=build /opt/venv/ /opt/venv/
COPY --from=build /app/ /app/
USER django
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=3 \
    CMD response="$(curl -fsS --noproxy '*' --max-time 3 --write-out '%{http_code}' http://127.0.0.1:8000/healthz)" \
    && [ "$response" = "$(printf 'ok\n200')" ]
CMD ["python", "-m", "photoblog.serve"]
