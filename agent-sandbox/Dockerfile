# ---------- frontend build ----------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---------- runtime ----------
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    FRONTEND_DIST=/app/frontend_dist

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg poppler-utils qpdf pandoc imagemagick ghostscript \
      tesseract-ocr bubblewrap zip unzip p7zip-full git curl \
      fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1001 agent

# The agent's Python stack: preinstalled so conversions work out of the box.
COPY backend/requirements-agent.txt /tmp/requirements-agent.txt
RUN pip install -r /tmp/requirements-agent.txt && rm /tmp/requirements-agent.txt

WORKDIR /app
COPY backend/requirements.txt ./backend-requirements.txt
RUN pip install -r backend-requirements.txt
COPY backend/ ./backend
COPY skills/ ./skills
COPY --from=web /frontend_dist ./frontend_dist

RUN mkdir -p /data && chown -R agent:agent /data /app
USER agent
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1
CMD ["python", "-m", "backend.run"]
