# syntax=docker/dockerfile:1
# Fase 19: imagen de producción multi-stage.
#   Stage 1 (node): compila el SPA de Vite → /build/dist
#   Stage 2 (python): sirve la API FastAPI + el SPA compilado en el MISMO
#   origen (autodetección de <repo>/frontend/dist vía FP_STATIC_DIR).
#
# Construir desde la raíz del repo:  docker build -f backend/Dockerfile -t finanza-pro .
# O bien: docker compose up --build  (ver docker-compose.yml)

# ---- Stage 1: build del frontend ----
FROM node:22-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- Stage 2: backend + SPA ----
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Usuario no-root creado primero, para que los COPY posteriores puedan
# usar --chown y el directorio de trabajo sea escribible por `finanza`
# (necesario si se usa la SQLite por defecto: ./finanza.db en /app/backend).
RUN useradd --create-home --shell /usr/sbin/nologin finanza

WORKDIR /app/backend

# Dependencias primero (capa cacheable). requirements-prod trae el driver
# de PostgreSQL (psycopg) para el despliegue con compose.
COPY backend/requirements.txt backend/requirements-prod.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-prod.txt

# Código del backend en /app/backend/app (importable como paquete `app`).
COPY --chown=finanza:finanza backend/app ./app

# El SPA compilado en /app/frontend/dist: parents[2] de app/main.py es
# /app, que es exactamente lo que autodetecta _resolve_static_dir().
COPY --chown=finanza:finanza --from=frontend /build/dist /app/frontend/dist

# WORKDIR/COPY anteriores dejan /app/backend como root:root; el usuario
# `finanza` necesita escribir ahí (SQLite por defecto: ./finanza.db).
# Fase 25: ./uploads (imágenes de empresa/garantías) también es del usuario
# `finanza`; en compose se monta un volumen nombrado encima.
RUN mkdir -p /app/backend/uploads
RUN chown -R finanza:finanza /app

USER finanza
EXPOSE 8000

# Un solo worker: el rate limiter es in-memory por proceso (ver docs).
CMD ["python3", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]