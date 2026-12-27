# The whole app in one image: the website, the API, the agent and the MCP server.

FROM node:26-slim AS website
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS packages
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
# Exactly the versions in uv.lock, and an error if it does not fit pyproject.toml.
RUN uv sync --locked --no-dev

FROM python:3.12-slim
# Python 3.12 does not know .webp, and browsers refuse a picture sent without its type.
RUN echo "image/webp webp" >> /etc/mime.types
ENV PATH=/srv/backend/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# A user that owns none of these files, so the app cannot change its own code.
RUN useradd --system --no-create-home genie
WORKDIR /srv/backend
COPY --from=packages /srv/backend/.venv .venv
COPY backend/alembic.ini backend/start.sh ./
COPY backend/alembic alembic
COPY backend/data data
COPY backend/app app
COPY --from=website /build/dist /srv/frontend/dist
USER genie
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD ["python", "-c", \
  "import os, urllib.request as r; r.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\") or 8000}/health', timeout=4)"]
CMD ["./start.sh"]
