# Finanza Pro

[![CI](https://github.com/jasonliriano/Finanza-Pro/actions/workflows/ci.yml/badge.svg)](https://github.com/jasonliriano/Finanza-Pro/actions/workflows/ci.yml)

SaaS de gestión de préstamos multiempresa: clientes, originación, motor
financiero (cuotas francesa/alemana/flat/bullet), pagos, cobranzas,
solicitudes públicas, garantías, contratos PDF, contabilidad de doble
partida, inversionistas, reportes gerenciales, notificaciones, auditoría y
consola de plataforma para superadmin. Doble puerto desde la Fase 24:
portal del prestatario (:3001) + panel del proveedor (:3002). PWA instalable.

## Stack

| Capa | Tecnología |
|---|---|
| API | Python 3.12+ · FastAPI · SQLAlchemy 2.0 (tipado Mapped) · PyJWT · bcrypt |
| BD | SQLite (desarrollo) · PostgreSQL 16 (producción, vía `FP_DATABASE_URL`) |
| Frontend | React 18 · TypeScript · Vite 5 · Tailwind 3 · react-router-dom 6 |
| Despliegue | Docker Compose (backend + Postgres) o uvicorn directo; mismo origen |

## Estructura del repositorio

```
backend/
  app/
    config.py          Settings pydantic-settings (prefijo FP_)
    db.py              engine/session SQLAlchemy 2.0
    models.py           ORM (PK String(32), company_id indexado, Enum no nativo)
    rbac.py             matriz Permission × rol (fuente de verdad)
    security.py         bcrypt, JWT, TOTP
    deps.py             get_current_user, require_permission, ensure_company, audit
    schemas.py          contratos Pydantic
    engine/             motor financiero puro (Decimal, sin FastAPI/ORM)
    routers/            14 routers de dominio + PWA
    services/           contract_pdf, ledger, notify, reports
  tests/                22 archivos de pruebas (+ conftest), 267 pruebas
  Dockerfile            multi-stage (node compila SPA → python sirve API+dist)
frontend/
  src/                  15 páginas, cliente HTTP con refresh single-flight
docs/
  DEVELOPMENT_PROGRESS.md   registro vivo de decisiones de diseño
  DEPLOYMENT.md             despliegue a producción
docker-compose.yml           Postgres + backend con healthchecks
.env.example                 todas las variables FP_ comentadas
```

## Desarrollo

```bash
# API (:8000)
cd backend && python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Frontend modo cliente — portal del prestatario (:3001, proxy /api → :8000)
cd frontend && npm install && npm run dev:client

# Frontend modo proveedor — panel de la empresa (:3002, proxy /api → :8000)
cd frontend && npm run dev:provider
```

El modo se elige con la variable `VITE_PORTAL=client|provider` (un solo
codebase React; `VITE_PORTAL=client` muestra el portal del prestatario con
registro por código de invitación, simulador, solicitud y "mis préstamos";
`VITE_PORTAL=provider` muestra el panel completo de la empresa).

El superadmin bootstrap se siembra al arrancar
(`jasonliriano11@gmail.com` / `mikejason1118`, configurable vía FP_*). La
cuenta legacy `superadmin@finanza.pro` se desactiva automáticamente al
arrancar si el bootstrap configurado es distinto y ya existe otro superadmin
activo (salvaguarda anti lockout).

## Pruebas

```bash
cd backend && python3 -m pytest tests/ -q -p no:warnings
```

267 pruebas: motor financiero (43), aislamiento multiempresa, E2E journeys
cruzados (Fase 18), despliegue (Fase 19) y portal cliente + configuración
financiera (Fase 24). CI en GitHub Actions
(`.github/workflows/ci.yml`): pytest en matriz Python 3.12/3.13/3.14,
build del frontend con Node 22 y smoke test de la imagen Docker.

## Producción

Ver [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Resumen: el backend sirve el
SPA compilado en el mismo origen (fallback SPA + `/assets` con hash), CORS
queda vacío por defecto y `docker compose up --build` levanta Postgres +
API con healthchecks. Fijar siempre `FP_SECRET_KEY` y las contraseñas de
bootstrap en `.env`.

## Decisiones técnicas clave

- **Dinero nunca float**: `Decimal` en el motor; los importes viajan por JSON
  como strings con formato `^\d+(\.\d{1,6})?$` de extremo a extremo.
- **Multiempresa estricto**: todo recurso cuelga de `company_id`; el acceso
  cruzado devuelve 404 (no se revela la existencia del recurso ajeno).
- **RBAC en backend**: 9 roles con matriz de permisos en `app/rbac.py`
  (fuente de verdad); el espejo del frontend sólo mejora la UX.
- **Estado derivado, no persistido**: el estado vivo de un préstamo se
  calcula en lectura desde el motor; `terms_snapshot` inmutable es la fuente
  única de condiciones.
- **Auditoría append-only**: guard ORM que impida UPDATE/DELETE sobre el
  libro de auditoría.

Registro completo de decisiones: [docs/DEVELOPMENT_PROGRESS.md](docs/DEVELOPMENT_PROGRESS.md).

## Estado del proyecto

**v1.2.0** — Fase 25: garantías con imágenes, portal cliente enriquecido,
PDFs informativos de marca y suplantación de empresa por el superadmin.
Historial de versiones en [CHANGELOG.md](CHANGELOG.md).

## Licencia

[MIT](LICENSE) © 2026 Jason Liriano.