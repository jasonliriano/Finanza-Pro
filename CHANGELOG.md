# Changelog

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