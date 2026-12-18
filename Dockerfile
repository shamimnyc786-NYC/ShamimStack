# syntax=docker/dockerfile:1
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY --link requirements.lock .
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --upgrade pip==26.3.1 setuptools==84.2.1 \
    && /opt/venv/bin/python -m pip install --no-deps --no-compile -r requirements.lock \
    && rm -rf \
        /opt/venv/lib/python3.12/site-packages/pip \
        /opt/venv/lib/python3.12/site-packages/pip-*.dist-info \
        /opt/venv/lib/python3.12/site-packages/setuptools \
        /opt/venv/lib/python3.12/site-packages/setuptools-*.dist-info \
    && rm -f /opt/venv/bin/pip /opt/venv/bin/pip3 /opt/venv/bin/pip3.12

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS runtime
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PYTHONNOUSERSITE=1 \
    HOME=/home/app \
    SHAMIMSTACK_DATA_DIR=/data
WORKDIR /app
# Keep the runtime tied to the digest-pinned base; update that digest to pick up OS fixes.
RUN groupadd --system app \
    && useradd --system --create-home --gid app --home-dir /home/app app \
    && mkdir -p /data \
    && rm -rf \
        /usr/local/lib/python3.12/site-packages/pip \
        /usr/local/lib/python3.12/site-packages/pip-*.dist-info \
        /usr/local/lib/python3.12/site-packages/setuptools \
        /usr/local/lib/python3.12/site-packages/setuptools-*.dist-info \
        /usr/local/bin/pip \
        /usr/local/bin/pip3 \
        /usr/local/bin/pip3.12 \
        /usr/local/lib/python3.12/ensurepip/_bundled \
    && chown app:app /home/app /data
COPY --link --from=builder /opt/venv /opt/venv
COPY --chown=app:app hud_engine.py local_delegate.py stack_runtime.py chatgpt_relay.py session_continuity.py ./
COPY --chown=app:app config/providers.toml ./config/providers.toml
COPY --chown=app:app jarvis_v2/jarvis_core/ ./jarvis_v2/jarvis_core/
USER app

STOPSIGNAL SIGTERM
EXPOSE 8771
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8771/ready', timeout=2)" || exit 1
CMD ["python", "hud_engine.py"]
