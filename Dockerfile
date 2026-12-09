FROM python:3.14-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_COMPILE=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copied on their own so dependency layers cache independently of app code.
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir --requirement requirements.txt

FROM builder AS test

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/build

RUN pip install --no-cache-dir --requirement requirements-dev.txt

COPY app ./app
COPY tests ./tests
RUN pytest -q

FROM python:3.14-slim AS runtime

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000

# Unprivileged user — the app never needs to write to the filesystem.
RUN useradd --create-home --uid 10001 vault

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY --chown=vault:vault app ./app

USER vault
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request,sys; \
sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

# ${ROOT_PATH:+...} expands to nothing when the variable is unset, so the
# default behaviour (served at the root) needs no special case.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} ${ROOT_PATH:+--root-path \"${ROOT_PATH}\"}"]
