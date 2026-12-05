# syntax=docker/dockerfile:1
# ---- 1. Build the web app ------------------------------------------------------------------------
FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. Python runtime that serves the API and the built web app ----------------------------------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN useradd --create-home --uid 10001 app && mkdir -p /data /projects && chown app:app /data /projects
WORKDIR /app/backend
COPY backend/requirements.lock ./
RUN pip install -r requirements.lock
COPY backend/app ./app
COPY config /app/config
COPY --from=web /web/dist /app/frontend/dist

# Inside the container the server listens on all interfaces; docker-compose.yml publishes the port
# on 127.0.0.1 only. RESEARCHOS_CONTAINER=1 acknowledges that.
ENV RESEARCHOS_HOST=0.0.0.0 \
    RESEARCHOS_PORT=8000 \
    RESEARCHOS_CONTAINER=1 \
    RESEARCHOS_DATA_DIR=/data \
    RESEARCHOS_PROJECTS_DIR=/projects
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["python", "-m", "app"]
