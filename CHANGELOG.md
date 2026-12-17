# Changelog

## v1.1.0 — Fase 24 en producción: doble puerto (2026-12-17)

El NAS sirve ahora **los dos portales**: panel proveedor en `:8000` (backend
FastAPI, mismo origen) y portal cliente en `:3001` (nginx).

### Nuevo
- **Portal cliente en producción** (`frontend/Dockerfile.portal` +
  `frontend/nginx-portal.conf`): imagen nginx que sirve el SPA compilado con
  `VITE_PORTAL=client` y proxyea `/api`, `/manifest.webmanifest`, `/sw.js` y
  `/icons/*` al backend. Mismo origen desde el navegador, sin CORS.
- **Servicio `portal`** en `docker-compose.yml` (`:3001`, depende del backend
  healthy) y `FP_TRUST_X_FORWARDED_FOR: "true"` en el backend: el nginx del
  portal sobrescribe XFF con `$remote_addr`, así cada prestatario tiene su
  propia ventana de rate limiting. Trade-off documentado en
  `docs/DEPLOYMENT.md` (acceso directo a `:8000` permitiría falsificar XFF).
- `frontend/package.json`: `build:client` incluye ahora `tsc -b` (paridad de
  type-check con el build del proveedor).

## v1.0.1 — corrección post-despliegue (2026-12-17)

Corrección de producción atrapada durante el smoke test del despliegue en
TrueNAS (Fase 22). Suite completa: 222 pruebas.

### Correcciones
- **Superadmin global (company_id NULL) ya no provoca 500**: los 6 endpoints
  que insertaban filas con `company_id=user.company_id` sin guard
  (GET/POST `/api/accounting/accounts`, POST `/api/accounting/entries`,
  GET `/api/accounting/trial-balance`, POST `/api/clients`,
  POST `/api/investments`) ahora pasan por `deps.ensure_company(user)` y
  devuelven 400 controlado "Esta operación requiere una empresa asignada".
  Los flujos con lookup company-scoped previo (préstamos, casos de cobranza,
  garantías, solicitudes) seguían devolviendo 404 limpio y no cambian.
- **Tests de regresión**: `backend/tests/test_superadmin_scoping.py` (9
  pruebas: 400 superadmin en los 6 endpoints, 404 limpio en los flujos con
  lookup previo, control positivo de flujo de empresa normal).

### Despliegue
- Stack desplegado y verificado en vivo en TrueNAS SCALE 25.10.8 (Docker
  28.3.1 + Compose v2.38.1) en `/mnt/App_Pool/finanza-pro`; contenedores
  backend (puerto 8000) + postgres:16-alpine con healthchecks. Secretos fuera
  del repo (`~/.config/finanza-pro/`, perms 600). Detalles en docs/DEPLOYMENT.md.

## v1.0.0 — cierre del proyecto (2026-12-17)

Primera versión estable. 20 fases de desarrollo, 213 pruebas automatizadas,
CI continuo en GitHub Actions y despliegue Docker verificado.

### Backend (Python · FastAPI · SQLAlchemy 2.0)
- **Arquitectura multiempresa estricta**: todo recurso cuelga de `company_id`;
  el acceso cruzado entre empresas devuelve 404 (no se revela existencia).
- **Auth**: JWT con refresh de un solo vuelo, bcrypt, TOTP (2FA), 9 roles con
  matriz RBAC (`app/rbac.py` como fuente de verdad), guarda de último admin.
- **Motor financiero puro** (`app/engine/`): francesa, alemana, flat al vencimiento,
  bullet y personalizada; estrategias de redondeo; mora derivada del motor.
  Nunca float: dinero como `Decimal` / strings JSON `^\d+(\.\d{1,6})?$`.
- **Dominio completo**: clientes, préstamos (ciclo de vida, pagos, reestructuración,
  liquidación), pagos y cobranzas, solicitudes públicas por token, garantías,
  contratos PDF server-side (reportlab), contabilidad de doble partida,
  inversionistas, reportes gerenciales, notificaciones in-app + outbox email.
- **Seguridad y auditoría**: libro de auditoría append-only (guard ORM), headers
  de seguridad + HSTS en producción, rate limiting 429, revocación por cambio
  de contraseña, ciclo de vida de empresas aplicado en cada request.
- **PWA**: manifest web, service worker, íconos generados con Pillow.

### Frontend (React 18 · TypeScript · Vite 5 · Tailwind 3)
- 15 páginas, cliente HTTP con refresh single-flight de 401, espejo RBAC UX,
  dinero formateado con aritmética de dígitos enteros, paleta fija de marca,
  iconos SVG (sin emojis), build de producción verificado.

### Despliegue y CI
- Mismo origen en producción: el backend sirve el SPA compilado (fallback SPA,
  `/assets` con hash), CORS vacío por defecto y configurable.
- Dockerfile multi-stage (node compila el SPA → python:3.12-slim como usuario
  no-root), docker-compose con Postgres 16 y healthchecks, `.env.example`.
- GitHub Actions: pytest en matriz Python 3.12/3.13/3.14, build del frontend
  con Node 22 + artefacto, construcción de imagen Docker + smoke test HTTP del
  contenedor real.

### Métricas de cierre
- 213 pruebas automatizadas (0 fallos), CI verde en los tres interpretes.
- Decisiones de diseño documentadas en `docs/DEVELOPMENT_PROGRESS.md`.