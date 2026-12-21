# =============================================================================
# Arsip Pintar — Backend Dockerfile
# =============================================================================
FROM python:3.12-slim AS deps

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

ARG APT_MIRROR=https://deb.debian.org/debian
RUN set -eux; \
    for f in /etc/apt/sources.list.d/*.sources /etc/apt/sources.list; do \
        [ -f "$f" ] || continue; \
        sed -i -E "s#https?://deb\.debian\.org/debian#${APT_MIRROR}#g" "$f"; \
    done; \
    apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=60 -o Acquire::https::Timeout=60 update; \
    apt-get install -y --no-install-recommends \
        build-essential \
        gcc \
        libpq-dev; \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./

RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt

# -----------------------------------------------------------------------------
# Runtime stage
# -----------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT_BE=7000 \
    MODELS_FOLDER=/app/models \
    HF_HOME=/app/.cache/huggingface \
    TRANSFORMERS_VERBOSITY=error

ARG APT_MIRROR=https://deb.debian.org/debian
RUN set -eux; \
    for f in /etc/apt/sources.list.d/*.sources /etc/apt/sources.list; do \
        [ -f "$f" ] || continue; \
        sed -i -E "s#https?://deb\.debian\.org/debian#${APT_MIRROR}#g" "$f"; \
    done; \
    apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=60 -o Acquire::https::Timeout=60 update; \
    apt-get install -y --no-install-recommends \
        libpq5 \
        curl \
        tar \
        poppler-utils \
        tesseract-ocr \
        tesseract-ocr-ind \
        tesseract-ocr-eng; \
    rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 1001 arsip && \
    useradd --system --uid 1001 --gid arsip --home /app arsip

WORKDIR /app

COPY --from=deps /opt/venv /opt/venv
COPY --chown=arsip:arsip . /app

# Siapkan folder volume model & cache agar bisa ditulis oleh user non-root `arsip`
# /app/config = volume untuk file override konfigurasi SSO (dikelola admin).
RUN mkdir -p /app/models /app/.cache/huggingface /app/config && \
    chown -R arsip:arsip /app/models /app/.cache /app/config && \
    chmod +x /app/docker-entrypoint.sh

USER arsip

EXPOSE 7000

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT_BE}/health || exit 1

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT_BE:-7000} --proxy-headers"]