# Multi-stage build: Node builds the frontend, Python serves the API and frontend/dist.
# Runs with no .env: test-send then answers 503 "SMTP not configured".

# ---- 1. frontend ----------------------------------------------------------
FROM node:24-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
# The repo's lockfile is written on Windows. Delete it inside the image and let npm resolve
# Linux's own native binaries (Rollup, esbuild, Tailwind oxide). Never npm ci here.
RUN rm -f package-lock.json && npm install --no-audit --no-fund
COPY frontend/ ./
RUN rm -f package-lock.json && npm run build

# ---- 2. backend -----------------------------------------------------------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000
WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend/ backend/
COPY data/ data/
COPY --from=frontend /build/frontend/dist frontend/dist

# Unprivileged user; it owns backend/ because the SQLite file (backend/app.db) is created there.
RUN useradd --create-home --uid 10001 proofr && chown -R proofr:proofr /app/backend
USER proofr

WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health', timeout=4)"
# On first start with an empty database the app loads data/*.csv and data/email_results.json.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
