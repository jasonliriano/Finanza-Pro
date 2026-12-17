# Despliegue a producción — Finanza Pro (Fase 19)

El modelo de despliegue es **mismo origen**: el backend FastAPI sirve además
el SPA compilado (`frontend/dist`). No hay segundo servicio web, no hay CORS
y el service worker PWA vive en el scope raíz de la API.

## Arquitectura

```
[Navegador] ── HTTPS (reverse proxy externo) ──> uvicorn :8000
                                                  ├── /api/*      → routers FastAPI
                                                  ├── /sw.js, /manifest.webmanifest, /icons/*  → PWA
                                                  ├── /assets/*    → StaticFiles (build Vite, nombres con hash)
                                                  └── resto GET    → fallback SPA (index.html)
```

- `_resolve_static_dir()` (`backend/app/main.py`) autodetecta `<repo>/frontend/dist`;
  se puede fijar explícitamente con `FP_STATIC_DIR`.
- El fallback SPA solo aplica a GET/HEAD sin extensión de archivo: las rutas
  `/api/*` desconocidas (con cualquier método) mantienen el 404 JSON y los
  archivos inexistentes (`.js`, `.png`, …) devuelven 404, nunca HTML.
- Las rutas PWA se registran antes que el catch-all, por lo que ganan.
- CORS queda **vacío por defecto** (`FP_CORS_ORIGINS=""`): solo configurar si
  el frontend se sirve desde otro origen. Nunca usar el comodín `*` con
  credenciales.

## Opción A: docker compose (recomendada)

Requisitos: Docker + Compose v2.

1. Preparar el entorno:

   ```bash
   cp .env.example .env
   # editar .env y fijar al menos:
   #   FP_SECRET_KEY (obligatoria)  p.ej. python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   #   FP_DB_PASSWORD
   #   FP_BOOTSTRAP_SUPERADMIN_PASSWORD
   ```

2. Levantar:

   ```bash
   docker compose up --build -d
   ```

   compose publica el backend en `:8000` con PostgreSQL 16 (volumen `pgdata`).
   El healthcheck golpea `/api/health` antes de marcar el servicio como sano.

3. Verificar:

   ```bash
   curl -s http://localhost:8000/api/health
   # {"status":"ok","app":"Finanza Pro","env":"production"}
   ```

   Abrir `http://localhost:8000/` → login con el superadmin bootstrap
   (credenciales de `.env`).

### Notas de la imagen

- Multi-stage: `node:22-alpine` compila el SPA; `python:3.12-slim` sirve la
  API. El usuario final es no-root (`finanza`).
- `backend/requirements-prod.txt` añade el driver de PostgreSQL
  (`psycopg[binary]`); no es necesario para desarrollo con SQLite.
- **Un solo worker de uvicorn**: el rate limiter es in-memory por proceso.
  Para escalar horizontalmente, sustituir `RateLimiter` por Redis (la
  interfaz ya está aislada en `app/main.py`).

## Opción B: sin Docker (systemd / supervisor)

```bash
# 1. Backend
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-prod.txt

# 2. Frontend (build de producción)
cd ../frontend
npm ci && npm run build        # genera dist/

# 3. Ejecutar (mismo origen: el backend detecta frontend/dist automáticamente)
cd ../backend
FP_ENVIRONMENT=production FP_SECRET_KEY=... FP_DATABASE_URL=postgresql+psycopg://... \
  .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Detrás de un reverse proxy (nginx/Caddy/Traefik) que terminen TLS:
`FP_ENVIRONMENT=production` activa HSTS en todas las respuestas.

## Variables de entorno

Ver `.env.example` (comentado y completo). Las críticas en producción:

| Variable | Por qué |
|---|---|
| `FP_SECRET_KEY` | Firma JWT. Si se filtra, se pueden forjar tokens. Rotarla revoca todas las sesiones. |
| `FP_ENVIRONMENT=production` | Activa HSTS y queda registrado en `/api/health`. |
| `FP_DATABASE_URL` | PostgreSQL en producción; SQLite solo para desarrollo. |
| `FP_BOOTSTRAP_SUPERADMIN_PASSWORD` | Contraseña inicial del superadmin sembrado. Cambiarla tras el primer login. |
| `FP_CORS_ORIGINS` | Vacío (mismo origen). Solo llenar si el frontend vive en otro origen. |
| `FP_STATIC_DIR` | Vacío (autodetección). Fijar si el backend se despliega sin el repo. |

## Comprobaciones post-despliegue

1. `GET /api/health` → 200 `{"status":"ok",...}`.
2. `GET /` → HTML del SPA (`<div id="root">`).
3. `GET /manifest.webmanifest` y `/sw.js` → 200 (scope PWA raíz).
4. `GET /api/ruta-inexistente` → 404 JSON (no HTML).
5. Login del superadmin → 200; las respuestas llevan
   `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` y, en
   production, `Strict-Transport-Security`.