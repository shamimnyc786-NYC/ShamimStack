# syntax=docker/dockerfile:1
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY requirements.lock .
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --no-cache-dir --upgrade pip==26.3.1 setuptools==83.0.0 \
    && /opt/venv/bin/python -m pip install --no-deps --no-cache-dir -r requirements.lock

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS runtime
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/app \
    SHAMIMSTACK_DATA_DIR=/data
WORKDIR /app
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/* \
    && /usr/local/bin/python -m pip install --no-cache-dir --upgrade pip==26.3.1 setuptools==83.0.0 \
    && groupadd --system app \
    && useradd --system --gid app --home-dir /home/app app \
    && mkdir -p /data \
    && chown app:app /data
COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app hud_engine.py ./hud_engine.py
USER app

USER root
# Security hardening: patch Debian OS CVEs (glibc/openssl/zstd), upgrade setuptools>=78.1.1, purge bundled pip-25.0.1
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && SEEN="" \
    && for py in "$(command -v python 2>/dev/null)" "$(command -v python3 2>/dev/null)" /usr/local/bin/python /opt/venv/bin/python /app/.venv/bin/python; do \
         [ -n "$py" ] && [ -x "$py" ] || continue; \
         real_py="$(readlink -f "$py" 2>/dev/null || echo "$py")"; \
         case " $SEEN " in *" $real_py "*) continue ;; esac; \
         SEEN="$SEEN $real_py"; \
         "$py" -m pip install --no-cache-dir --upgrade "pip==26.3.1" "setuptools>=78.1.1" 2>/dev/null || true; \
       done \
    && rm -rf /usr/local/lib/python*/ensurepip/_bundled /usr/lib/python*/ensurepip/_bundled /root/.cache/pip
USER app

EXPOSE 8771
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8771/health', timeout=2)" || exit 1
CMD ["python", "hud_engine.py"]
