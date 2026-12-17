# Despliegue a producción — Finanza Pro (Fase 25)

El modelo de despliegue es **mismo origen** en cada puerto: el backend
FastAPI sirve además el SPA compilado del **panel proveedor** (`frontend/dist`,
build por defecto) y un segundo contenedor nginx sirve el SPA del **portal
cliente** en `:3001` proxyeando `/api` al backend. No hay CORS y el service
worker PWA vive en el scope raíz de la API.

## Arquitectura (doble puerto, Fase 24)

```
[Prestatario]  ──> nginx :3001 (portal, SPA modo cliente)
                     ├── /api/*                        → proxy → backend:8000
                     ├── /manifest.webmanifest, /sw.js,  → proxy → backend:8000
                     │   /icons/*
                     └── resto                          → SPA del cliente
[Panel proveedor] ──> uvicorn :8000
                     ├── /api/*      → routers FastAPI
                     ├── /sw.js, /manifest.webmanifest, /icons/*  → PWA
                     ├── /assets/*    → StaticFiles (build Vite proveedor)
                     └── resto GET    → fallback SPA (index.html)
```

- El portal (nginx) y el backend corren en la misma red de compose: el
  hostname `backend` se resuelve por DNS de Docker. nginx necesita el backend
  disponible al cargar su config; el `depends_on: condition: service_healthy`
  + `restart: unless-stopped` garantizan la convergencia.
- **Rate limiting con XFF**: el nginx del portal SOBRESCRIBE
  `X-Forwarded-For` con `$remote_addr` (no lo añade) y el backend corre con
  `FP_TRUST_X_FORWARDED_FOR=true`, así cada prestatario recibe su propia
  ventana de rate limiting en vez de compartir la IP del contenedor nginx.
  **Trade-off aceptado**: un usuario del tailnet con acceso directo a `:8000`
  podría falsificar XFF y evadir el rate limiting; si eso importa, exponer el
  portal detrás del mismo proxy externo que termine TLS y desactivar el
  acceso directo a `:8000`.
- `frontend/Dockerfile.portal`: multi-stage `node:22-alpine` (build
  `npm run build:client`, que hornea `VITE_PORTAL=client`) → `nginx:alpine`
  con `frontend/nginx-portal.conf`. El build cliente NO registra service
  worker (lo decide `main.tsx`), pero el manifest y los íconos los sirve el
  backend en runtime: nginx los proxyea.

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
6. Portal cliente (`:3001`): `GET /` → HTML del SPA cliente;
   `GET /api/health` a través del proxy → 200; el bundle JS del portal no
   contiene etiquetas exclusivas del proveedor (p.ej. "Gestión de
   préstamos"), señal de que `VITE_PORTAL=client` se horneó bien.

## Despliegue real realizado: TrueNAS SCALE (Fase 22)

Desplegado y verificado en vivo el 2026-12-16 en el NAS del usuario.

> **Importante (post-registro)**: desde el 2026-12-16 la app vive como
> **Custom App registrada en el framework de Apps de TrueNAS** (aparece en
> Apps → Installed Apps junto a `inventario-facil`), no como stack crudo de
> compose. Los contenedores son ahora `ix-finanza-pro-backend-1` /
> `ix-finanza-pro-db-1` y el volumen de Postgres es `ix-finanza-pro_pgdata`.
> El registro se hizo con `midclt call app.create` (`custom_app: true` +
> `custom_compose_config_string`); ver sección final de DEVELOPMENT_PROGRESS.md.
> La URL de acceso no cambió: `http://100.101.103.78:8000` (Tailscale) /
> `http://10.0.0.15:8000` (LAN).

- **Host**: TrueNAS SCALE 25.10.8 (base Debian 12), Docker 28.3.1,
  Compose v2.38.1, 4 CPUs / 7.5 GiB RAM. Acceso SSH como `truenas_admin`
  (usuario del grupo `builtin_administrators` pero NO del grupo `docker`:
  todos los comandos docker van con `sudo`).
- **Ubicación**: fuente en `/mnt/App_Pool/finanza-pro` (no en el pool `tank`,
  que tenía 0 GB libres; el docker root vive en App_Pool con ~85G libres).
  Contenedores: `finanza-pro-backend-1` (puerto 8000 publicado) +
  `finanza-pro-db-1` (postgres:16-alpine, volumen `pgdata`), ambos con
  healthchecks. Build de la imagen ON NAS: 42s, sin OOM.
- **Secretos**: generados con `secrets.token_urlsafe` y almacenados fuera del
  repo en `~/.config/finanza-pro/nas-credentials.env` (perms 600): credenciales
  SSH del NAS + `FP_SECRET_KEY`, `FP_DB_PASSWORD`,
  `FP_BOOTSTRAP_SUPERADMIN_PASSWORD`, `NAS_APP_URL`. El `.env` del NAS vive en
  el propio NAS con perms 600. Nada de secretos en git.
- **Transferencia**: sin sshpass disponible; todo vía paramiko (SSH + SFTP).
  Script idempotente de despliegue: tarball del repo (excluye .git,
  node_modules, dist, caches, DBs de dev) → SFTP → extracción → `.env` →
  `sudo docker compose up -d --build`.
- **Smoke test en producción**: `/api/health` 200; login superadmin 200;
  SPA y `/login` sirven el root; 404 JSON en `/api/*` desconocido;
  `/manifest.webmanifest` e íconos PWA 200; endpoints autenticados 200;
  401 sin token. El smoke test atrapó el bug del superadmin global (500 →
  corregido con guards `deps.ensure_company` en 6 endpoints; ver Fase 22 en
  DEVELOPMENT_PROGRESS.md). App en `http://100.101.103.78:8000` (Tailscale;
  para acceso externo se puede exponer con el cloudflared ya presente en el NAS).
## Doble puerto en producción: TrueNAS SCALE (Fase 24)

Desplegado y verificado en vivo el 2026-12-17. El NAS ahora sirve **los dos
portales**:

- `http://100.101.103.78:8000` → panel **proveedor** (SPA build por
  defecto, servido por el backend FastAPI en mismo origen).
- `http://100.101.103.78:3001` → portal **cliente** (nginx sirviendo el SPA
  `VITE_PORTAL=client` y proxyeando `/api` + PWA al backend).

### Piezas nuevas

- `frontend/nginx-portal.conf`: config de nginx del portal (proxy `/api/`,
  `/manifest.webmanifest`, `/sw.js`, `/icons/` → `backend:8000`; fallback SPA;
  headers de seguridad solo en las respuestas que sirve nginx; XFF
  sobreescrito con `$remote_addr`).
- `frontend/Dockerfile.portal`: build multi-stage
  `node:22-alpine` (`npm run build:client`) → `nginx:alpine`.
- `docker-compose.yml`: servicio `portal` (`:3001`, `depends_on` backend
  healthy) + `FP_TRUST_X_FORWARDED_FOR: "true"` en el backend.

### Nota sobre el compose rendered de TrueNAS

En el NAS la app vive como Custom App del framework de Apps, cuyo compose
renderizado (`.../app_configs/finanza-pro/versions/1.0.0/templates/rendered/docker-compose.yaml`)
lo regenera TrueNAS. El script de despliegue de Fase 24
(`~/.config/finanza-pro/nas_deploy_portal.py`) parchea ese YAML con PyYAML
para añadir el servicio `portal` y el env `FP_TRUST_X_FORWARDED_FOR`. Si
TrueNAS regenera el compose (update/reinstall de la app), volver a ejecutar
ese script restaura el servicio `portal`.

## Restructuración Fase 25 en producción: TrueNAS SCALE

Desplegado y verificado en vivo el 2026-12-17 (commit `135df9a`). Script de
despliegue: `~/.config/finanza-pro/nas_deploy_fase25.py` (mismo flujo de 7
etapas que el de Fase 24: tarball git-archive → SFTP → swap del fuente
preservando `.env` → tags de rollback → build de ambas imágenes → parcheo
idempotente del compose rendered → poll healthy). Smoke test:
`~/.config/finanza-pro/nas_smoke_fase25.py` (31/31 checks).

### Piezas nuevas de infraestructura en el NAS

- **Volumen nombrado `uploads`** montado en `/app/backend/uploads` del
  backend (`FP_UPLOAD_DIR=/app/backend/uploads`): persiste las imágenes
  subidas (logos de empresa, fotos de garantías) entre reconstrucciones de
  imagen. El parche del compose rendered lo añade de forma idempotente
  (env + volumen del servicio + volumen de nivel superior).
- Las columnas nuevas de Fase 25 (perfil de empresa, `impersonated_company_id`
  en refresh tokens, campos de garantía/colateral) se aplican solas al primer
  arranque vía `ensure_columns()` (ALTER idempotente, sin Alembic).

### Verificado en vivo (smoke 31/31)

- Health, CSP, SPA proveedor (`:8000`) y SPA portal (`:3001` + proxy `/api`).
- Login superadmin (en prod el email bootstrap es `mjliriano@gmail.com`,
  override vía `FP_BOOTSTRAP_SUPERADMIN_EMAIL` en el `.env` del NAS; el
  cambio de ops del 2026-12-17 dejó la cuenta legacy
  `superadmin@finanza.pro` desactivada en la DB).
- Flujo completo de impersonación: impersonate → `/api/auth/me` con rol
  efectivo `company_admin` → paridad in-company (`/api/clients` 200) →
  `/api/superadmin/*` 403 by design → exit 204 → el token original del
  superadmin sigue vigente. Auditoría `superadmin.impersonation_started/ended`
  presente.
- Perfil de empresa GET/PUT; logo: MIME inválido rechazado 415, PNG válido
  aceptado y borrado (limpieza); montaje del volumen `uploads` y env
  `FP_UPLOAD_DIR` confirmados vía `docker inspect`.

### Rollback

Cada despliegue taggea las imágenes anteriores como
`finanza-pro-{backend,portal}:rollback-<TS>`. Para revertir:

```bash
sudo docker compose -p ix-finanza-pro -f <compose rendered> up -d \
  # tras fijar image: finanza-pro-backend:rollback-<TS> / portal igual
```

El fuente anterior queda en `/mnt/App_Pool/finanza-pro.bak-<TS>` y el `.env`
de producción nunca se pisa (el script lo preserva y restaura).
