# DEVELOPMENT_PROGRESS — FINANZA PRO

Registro vivo de decisiones técnicas y correcciones. Cada decisión de diseño se documenta aquí en el momento en que se toma (requisito de autonomía del proyecto).

## Estado general

| Fase | Estado |
|---|---|
| 1. Arquitectura | ✅ Completada |
| 2. Infra / Auth / Multiempresa | ✅ Completada |
| 3. Frontend | ✅ Completada (React 18 + TS + Vite 5 + Tailwind 3; 15 páginas, build limpio) |
| 4. Clientes | ✅ Completada |
| 5. Motor financiero | ✅ Completada (43/43 tests de motor) |
| 6. Préstamos | ✅ Completada (ciclo de vida, pagos, reestructuración, liquidación) |
| 7. Pagos / Cobranzas | ✅ Completada (mora derivada del motor, casos de cobranza) |
| 8. Solicitudes digitales | ✅ Completada (enlace público por empresa, aprobación crea Cliente+Loan) |
| 9. Garantías | ✅ Completada (CRUD ligado a préstamo, ciclo de vida active→released/executed) |
| 10. Contratos PDF | ✅ Completada (generación server-side con reportlab, desde snapshot firmado) |
| 11. Contabilidad doble partida | ✅ Completada (libro cuadrado, asientos automáticos de desembolso/cobro, manual, balance de comprobación) |
| 12. Inversionistas | ✅ Completada (aportes con usuario o externo, retiro unidireccional, rendimiento estimado por prorrata) |
| 13. Reportes | ✅ Completada (portfolio, aging, monthly-flow, income-statement, cash-position; solo lectura) |
| 14. Notificaciones | ✅ Completada (in-app + outbox email persistido, 7 triggers de negocio, buzón personal) |
| 15. PWA | ✅ Completada (manifest web, service worker, íconos generados con Pillow; rutas fuera del prefijo /api/) |
| 16. Superadmin | ✅ Completada (ciclo de vida de empresas active/suspended/closed aplicado en CADA request, visión global de usuarios, métricas de plataforma, bloqueo inmediato de tenants suspendidos) |
| 17. Seguridad / Auditoría | ✅ Completada (guard ORM append-only, endpoint de auditoría con filtros/RBAC, headers de seguridad + HSTS en production, rate limiting 429 con headers, revocación por cambio de contraseña) |
| 18. Pruebas integrales | ✅ Completada (9 journeys E2E cruzando módulos: ciclo de préstamo, solicitud pública, aislamiento multiempresa, matriz RBAC, guarda de admin, cobranza, balance contable, inversiones, consistencia de reportes) |
| 19. Producción / despliegue | ✅ Completada (backend sirve el SPA compilado en mismo origen con fallback SPA; CORS configurable; docker-compose Postgres; `.env.example`; Dockerfile multi-stage; docs/DEPLOYMENT.md) |
| 20. CI continuo | ✅ Completada (GitHub Actions: pytest en matriz Python 3.12/3.13/3.14, build del frontend con Node 22 + artefacto dist, construcción de imagen Docker + smoke test HTTP del contenedor; fix de permisos no-root en Dockerfile) |
| 21. Cierre / v1.0.0 | ✅ Completada (LICENSE MIT, CHANGELOG.md, tag anotado v1.0.0, GitHub Release; suite 213/213 + CI verde en los 5 jobs) |
| 22. Producción NAS + bugfix | ✅ Completada (despliegue vivo en TrueNAS SCALE vía docker compose; fix de 500 del superadmin global: 6 endpoints con guard `ensure_company` → 400 controlado; suite 222/222) |
| 23. Auditoría integral (P0–P4) | ✅ Completada (seguridad bloqueante, PWA real con SW v2, bugs funcionales, UX/intuición: dark mode, modales accesibles, tour de onboarding, guía de usuario en español, limpieza + ESLint react-hooks; suite 252/252) |
| 24. Doble puerto (portal cliente :3001 + panel proveedor :3002) | 🔄 En progreso (backend completo: 267/267; frontend en curso) |

**Proyecto cerrado en v1.0.0; auditoría Fase 23 completada. Fase 24 (doble puerto) en progreso.** Suite 267 pruebas backend en verde.

## Decisiones de diseño

### General
- **Monorepo**: `backend/` (Python/FastAPI/SQLAlchemy) + `frontend/` (React/TS/Vite/Tailwind) + `docs/`.
- **Dinero siempre `Decimal`**: nunca float. `app/engine/decimal_utils.py` expone `D()`, `money()`, `quantize_money()`, `rate_dec()`. `WORKING_PREC=28`. Cuantización HALF_UP por defecto a 2 decimales para importes.
- **SQLAlchemy 2.x**: PK `String(32)` con `default=new_id` (hex uuid4); `company_id` FK con `ondelete="CASCADE"` e indexado; `Enum(..., native_enum=False)`; `DateTime(timezone=True)` con `default=utcnow` (helper en `app/models.py`).
- **SQLite en desarrollo, PostgreSQL en producción**: `settings.database_url` vía `FP_DATABASE_URL`; docker-compose preparado para Postgres+Redis+S3 (Docker no disponible en este entorno; el esquema es portable).
- **Estado vivo de préstamos no se persiste**: se deriva en tiempo de lectura desde el motor (patrón `snapshot inmutable → estado derivado`). `terms_snapshot` es la fuente única de verdad de condiciones.
- **APIs**: FastAPI con dependencias `get_current_user`, `require_permission`, `ensure_company` (`app/deps.py`). POST devuelve 201; duplicado → 409; cross-company → 404 (no filtrar existencia).
- **Auditoría**: `deps.audit(db, user, "entidad.accion", entity=..., entity_id=..., detail=..., ip_address=...)` tras cada mutación. Inmutable por diseño (append-only, sin UPDATE/DELETE expuestos).

### Motor financiero (`app/engine/`)
- Independiente de FastAPI/SQLAlchemy: solo `Decimal` y fechas Python. Reutilizable desde API y CLI.
- **Fechas**: `LoanTerms.start_date` es el período 0 (desembolso); la cuota 1 vence `start_date + 1 período`. `terms_from_dict` acepta snapshots antiguos con clave `first_payment_date` (fallback a `start_date`).
- **Método francés**: `_french_payment` calcula `P·i·(1+i)ⁿ/((1+i)ⁿ−1)` con `pow_dec` a precisión de trabajo; última cuota ajusta capital al saldo restante. **Caso de referencia verificado**: P=100000, 1% mensual, n=12 → pmt exacto 8884.878867… → **8884.88 HALF_UP**. (El checkpoint anterior afirmaba 8884.87; se verificó con `decimal` a prec=50 que la referencia clásica correcta es 8884.88. El test que esperaba 8884.87 era el equivocado; se corrigió el test.)
- **Método alemán**: capital repartido por resto mayoritario en centavos enteros (`divmod(total_cents, n_amort)`); sin ajuste de última cuota.
- **Conversión de tasa**: NOMINAL (`rate/ppy`), con guard para `r_annual == 0` en `schedule.py`.
- **Mora**: gracia en días (`días efectivos = max(0, days_late − grace_days)`); fee proporcional `amount × (daily_rate_pct/100) × días efectivos`. Gate de flat_fee corregido en `mora.py:45`.
- **Pagos**: `apply_payment(sched, payments, as_of=None)` devuelve `LoanView`; orden por fecha estable; cada pago recorre TODAS las líneas imputando interés primero y luego capital; excedente fluye a la siguiente línea; sobrepago queda como crédito no aplicado (`sched._unapplied_credit`). El router fija SIEMPRE `payment_date` en cada `PaymentEvent` (None provoca TypeError en sorted).
- **`LineStatus`** es `Enum` puro (PENDING/PAID/OVERDUE/PARTIAL) definido en `types.py`; `_line_state` compara por identidad (`is`).
- **`as_of=None`**: todas las líneas impagas cuentan como `overdue_amount > 0` con `max_days_overdue == 0`, status OVERDUE.
- **`terms_from_dict(terms_to_dict(t)) == t`** (roundtrip exacto); `LoanTerms.__post_init__` lanza `ValueError` para `installments < 1`, `grace_periods >= installments`, `start_date=None`; convierte strings→enums (incluido `round_strategy`).
- **`build_schedule` lanza `ValueError` para `method == CUSTOM`**; `build_custom_schedule` exige exactamente `installments` importes y cierra el saldo final a 0.

### Préstamos (Fase 6)
- Modelos `Loan` (con property `terms` → `terms_snapshot`) y `LoanPayment`.
- Endpoints: POST/GET/PATCH loans, approve (doble aprobación → 409), restructure, payments, status, settlement.
- **Reestructuración**: reemplaza `terms_snapshot` por la tabla recalculada (`recalculate_after_payment`); histórico de pagos se conserva; sobrepagos quedan como crédito no aplicado; solo préstamos `active`; cartera liquidada → 409.
- **Liquidación anticipada**: `early_settlement(sched, as_of=...)` → dict `{capital_balance, interest_pending, late_fees, total_payoff, as_of, lines}`; endpoint usa `_rebuild_view` (con pagos).
- RBAC: `manager` loan_read/write/approve/restructure + payment_register/collection_manage/accounting_read/investor_read/report_read; `credit_officer` loan_read/write + payment_register (SIN approve/restructure); `cashier`/`collector` solo loan_read + payment_register (collector además collection_manage); `accountant` loan_read + accounting_read/write + report_read.

### Cobranzas (Fase 7)
- Mora **derivada del motor** (no persistida): endpoint de mora computa días de atraso e importes en tiempo de lectura.
- `CollectionCase` es la unidad de trabajo del cobrador; máximo UN caso abierto por préstamo (409 al abrir si ya existe o si el préstamo no está activo/en mora); cross-company → 404.
- RBAC real: `collection_manage` = company_admin, manager, collector (credit_officer NO tiene collection_manage); endpoints de mora usan `loan_read` (cashier/collector pueden ver).

### Solicitudes digitales (Fase 8)
- `LoanApplication` con identificación del solicitante + condiciones financieras solicitadas; estados pending/approved/rejected.
- **Enlace público por empresa**: `POST /api/public/applications/{token}` sin autenticación; token = `Company.application_token` (String(32), unique). Token inválido o empresa no activa → 404 (no se filtra estado).
- La moneda NO se acepta del formulario público: se fija desde `Company.currency` (decisión de seguridad).
- Aprobación (requiere `loan_approve`; solo company_admin/manager): crea o **reutiliza** Client por UniqueConstraint company+documento (reactiva si fue desactivado) y genera el snapshot de condiciones desde lo solicitado (start_date = fecha de aprobación = desembolso); el Loan nace "pending" y se activa con el flujo estándar. Doble decisión → 409.
- Validación de identidad fiscal replicada del patrón de clients: cédula exige first_name+last_name, RNC exige name (422 si falta).
- Lectura de solicitudes: `loan_read` (incluye credit_officer/cashier); decisión: `loan_approve`; enlace público: `company_manage`.

### Garantías (Fase 9)
- Modelo `Collateral`: ligado a `Loan` (FK ondelete CASCADE), tipos `vehiculo|inmueble|nomina|pagare|aval_personal|otro`, valor estimado informativo (NO altera el motor financiero), ciclo de vida `active → released|executed`.
- Endpoints: listado/creación anidadas en `/api/loans/{loan_id}/collaterals`; detalle/edición/eliminación y transiciones `/api/collaterals/{id}[/release|/execute]`.
- RBAC: lectura con `loan_read`, gestión con `loan_write` (cashier/collector solo leen; la garantía se gestiona desde el lado crédito).
- Solo garantías `active` se editan/eliminan/liberan/ejecutan; transición sobre garantía ya liberada/ejecutada → 409 (trazabilidad inmutable). Eliminación solo de activas; liberadas/ejecutadas quedan como histórico.
- Cross-company → 404 (mismo patrón `_get_*` que préstamos/cobranzas). Auditoría: `collateral.created/updated/deleted/released/executed`.

### Contratos PDF (Fase 10)
- Servicio `app/services/contract_pdf.py` con **reportlab** (platypus): contrato de mutuo con partes, condiciones financieras desde `terms_snapshot`, garantías activas, tabla de amortización teórica del motor y bloque de firmas.
- El contrato es documento CONTRACTUAL, no estado de cuenta: no incluye pagos aplicados ni mora acumulada (se genera desde el snapshot firmado, fuente única de verdad).
- Endpoint `GET /api/loans/{loan_id}/contract.pdf` (RBAC `loan_read`, cross-company 404); auditoría `loan.contract_generated`.
- Money formateado con separadores de miles y 2 decimales (`_fmt_money`); tasas con 6 decimales.
- 5 tests (generación, garantías incluidas, 404 inexistente, aislamiento cross-company, rol auditor con solo lectura).

### Contabilidad doble partida (Fase 11)
- Modelos `Account` (plan contable por empresa, código único), `JournalEntry` (inmutable tras creado; correcciones vía reverso) y `JournalLine` (una cuenta, debe o haber, nunca ambos > 0).
- Servicio `app/services/ledger.py`: `ensure_chart` siembra plan estándar por empresa (1100 Caja, 1200 CxC aprestatarios, 1300 mora por cobrar, 2100 sobrepagos/crédito, 4100 intereses, 4200 mora, 5100 gastos); `post_entry` valida Σdebe==Σhaber y rechaza negativos/debe+y-haber; `post_disbursement` y `post_payment` son los asientos automáticos.
- **Asientos automáticos enganchados en el flujo de préstamos**: aprobación → debe 1200 / haber 1100 por el principal; registro de pago → debe 1100 el total cobrado, abonos a 4100 (intereses) y 1200 (capital) calculados como **delta real del motor** (`view_before` vs `view_after`), sobrante → 2100. La contabilidad refleja el motor, no cálculos paralelos.
- Router `app/routers/accounting.py`: plan de cuentas (GET/POST), asientos (GET lista con filtros loan/source, GET detalle, POST manual), balance de comprobación. RBAC: lectura `accounting_read`, asientos manuales `accounting_write` (company_admin y accountant; manager/auditor solo lectura).
- 9 tests (siembra del plan, asiento de desembolso, asiento de cobro cuadrado, balance de comprobación, manual descuadrado 422, manual cuadrado 201, cuenta duplicada 409, RBAC por rol, aislamiento entre empresas).

### Inversionistas (Fase 12)
- Modelo `Investment`: aporte de capital por empresa; identidad del inversionista por **usuario** (`investor_user_id` FK users, ondelete SET NULL) o por **nombre externo** (`investor_name`); el router exige exactamente una vía (si viene usuario, el nombre se autocompleta con `full_name`). Amount `Numeric(18,2)` > 0 validado en router (422).
- Ciclo de vida `active → withdrawn` unidireccional (segundo retiro → 409); sin borrado físico (trazabilidad).
- **Rendimiento estimado NO se persiste**: se deriva en lectura en `GET /api/investments/summary` como prorrata del ingreso neto por intereses (Σhaber−Σdebe de la cuenta 4100 del libro Fase 11) sobre el capital activo de cada inversionista. Decisión: el libro contable es la fuente de verdad del rendimiento, no cálculos paralelos.
- RBAC: lectura `investor_read` (company_admin, manager, investor), gestión `investor_manage` (solo company_admin). El rol `investor` solo ve sus propios aportes (filtro por `investor_user_id`); el acceso ajeno devuelve 404 uniforme (no se filtra existencia).
- Endpoints: POST/GET `/api/investments`, GET `/api/investments/summary`, GET `/api/investments/{id}`, POST `/api/investments/{id}/withdraw`. Auditoría `investment.created` / `investment.withdrawn`.
- 9 tests (aporte con usuario, externo, sin identidad 422, monto ≤ 0 422, usuario inexistente 404, ciclo de retiro, prorrata 3:1 del resumen, rol investor solo lo suyo, aislamiento entre empresas).

### Reportes gerenciales (Fase 13)
- **Principio: los reportes son solo lectura, sin auditoría y sin persistencia.** Todo se deriva en tiempo de lectura del estado vivo del motor (snapshot `terms_snapshot` + pagos) y del libro contable (Fase 11). Ningún reporte duplica cálculos financieros: reutiliza `app/engine/service.py`.
- Servicio compartido `app/services/reports.py`: `rebuild_view(db, loan, as_of=None)` — los DOS `_rebuild_view` duplicados (routers/loans.py y collections.py) ahora delegan en él (refactor deduplicación).
- **5 endpoints GET bajo RBAC `report_read`** (company_admin, manager, credit_officer, accountant, auditor; cashier/collector → 403):
  - `GET /api/reports/portfolio`: cartera viva por préstamo **activo** (excluye pending y paid_off) + totales agregados. Dinero como string.
  - `GET /api/reports/aging`: buckets 1-30/31-60/61-90/90+ según días REALES `(as_of − due_date)`; acepta Query `as_of` (default `date.today()`). Solo cuenta líneas no pagadas con días > 0; amount = interés no pagado + capital no pagado.
  - `GET /api/reports/monthly-flow`: desembolsos por mes de `approved_at` vs cobros por mes de `payment_date`, clave "YYYY-MM" en orden cronológico. NO acepta `as_of`.
  - `GET /api/reports/income-statement`: desde `ledger.trial_balance` filtrando type income/expense; totales ingresos/gastos/neto. NO acepta `as_of`.
  - `GET /api/reports/cash-position`: caja/CxC/mora/sobrepagos desde el libro (1100/1200/1300/2100/4100/4200) + saldo de cartera vivo del motor; acepta Query `as_of` (para la mora derivada).
- Decisión de diseño: el estado "vencido" del portfolio se deriva con `as_of=None` (patrón documentado: todas las líneas impagas cuentan como vencidas con días 0) porque el portfolio es fotografía del día presente; para días reales existe el endpoint de aging con `as_of` explícito.
- Dinero Decimal→string en esquemas vía helper `_strmoney` (Pydantic v2 NO coerciona Decimal→str; los campos `str` de salida requieren conversión explícita).
- 15 tests (`test_reports_phase13.py`): portfolio con totales exactos y pago que reduce saldo; exclusión de pending/paid_off; aging determinista con `as_of` explícito (buckets 1-30:0/31-60:1/61-90:1/90+:2 para plan francés inicio 2026-01-01, as_of 2026-06-01; antes del primer vencimiento todo 0; pago reduce buckets); monthly-flow cronológico con desembolso en mes actual; income-statement 0.00 sin cobros → 1000.00 tras cuota 1; cash-position cruza libro+motor (caja −91115.12, CxC 92115.12, neto 1000.00); RBAC 403 cashier/collector + manager 200; aislamiento cross-company en los 5; 401 sin token; lecturas NO generan auditoría.

### Notificaciones (Fase 14)
- **Dos canales persistentes**: buzón in-app (`Notification`: company_id, user_id, kind, title, body, entity, entity_id, read_at, created_at) y outbox de email (`EmailMessage`: company_id, to_email, subject, body, status pending/sent/failed, created_at, sent_at). **El outbox NUNCA hace SMTP inline**: es infraestructura persistida (en producción un worker lo drena; en tests el outbox ES el canal funcional).
- Servicio `app/services/notify.py`: `notify_roles(db, company_id, roles, kind, title, body, entity, entity_id)` resuelve usuarios ACTIVOS por rol y crea Notification + EmailMessage (to_email=user.email, status="pending"); NO hace commit (el router commitea). `notify_user` retorna 0 si `user.company_id is None` (superadmin no tiene buzón de empresa). Constantes `COLLECTION_ROLES=[company_admin, manager, collector]` y `CREDIT_ROLES=[company_admin, manager]`.
- **7 triggers de negocio** (todos con entity/entity_id cuando aplica): application.submitted→CREDIT_ROLES (applications.py); loan.approved→COLLECTION_ROLES (loans.py); loan.restructured→COLLECTION_ROLES (loans.py); payment.registered→COLLECTION_ROLES (loans.py); loan.settled→COLLECTION_ROLES (loans.py al pasar a paid_off); collection.case_opened→COLLECTION_ROLES + direccional al cobrador asignado (collections.py); investment.withdrawn→[company_admin] (investments.py).
- Decisión: leer/marcar notificaciones NO genera auditoría (estado de UX, no mutación de negocio).
- API: GET /api/notifications (filtro `unread` bool|null, paginado, orden created_at.desc()), GET /api/notifications/unread-count, POST /api/notifications/{id}/read (idempotente: conserva el primer read_at; 404 uniforme si no es propia), POST /api/notifications/read-all (UPDATE masivo). Buzones son estrictamente personales: cada usuario solo ve las suyas.
- 12 tests (`test_notifications_phase14.py`): application.submitted llega a admin+manager con entity; loan.approved llega al grupo COLLECTION_ROLES (admin y cobrador); payment.registered/notificaciones acumulativas del ciclo completo; loan.settled al liquidar; collection.case_opened grupal + direccional al asignado; investment.withdrawn solo company_admin; unread-count y read idempotente; read-all masivo; aislamiento cross-company; 401 sin token; outbox con destinatarios correctos.

### PWA (Fase 15)
- **Infraestructura PWA servida desde el backend** (`app/routers/pwa.py`): `/manifest.webmanifest` (application/manifest+json), `/sw.js` (application/javascript, `Cache-Control: no-cache` + `Service-Worker-Allowed: /`) y `/icons/{name}` (PNG generados en memoria con Pillow, cacheados a nivel de módulo — sin binarios en el repositorio). El futuro frontend Vite registrará `/sw.js` y enlazará el manifest.
- **Las rutas PWA viven fuera del prefijo `/api/`**: el rate limiting solo aplica a `/api/*`, así que el shell PWA sigue servible aunque la API se sature (verificado con test mutando `limiter.per_minute`).
- **Íconos**: 192/512 con esquinas redondeadas (propósito "any", fondo transparente) y 512 maskable a sangre completa (esquinas opacas) con el glifo dentro de la zona segura central 80%. Glifo de marca: fondo #10243A con tres barras ascendentes #10B981. Deterministas (dos peticiones → bytes idénticos).
- **Service worker**: precache del shell PWA; API GET network-first con respaldo offline; estáticos cache-first; **las rutas `/api/auth/` nunca se cachean** (el guard va antes del manejo genérico de `/api/`); limpieza de cachés obsoletas en activate; fallback offline "Sin conexión" (HTML inline, paleta del proyecto).
- **Paleta fija respetada**: theme_color #10243A, background_color #F5F7FA; `display: standalone`, `lang: es`, categories finance/business.
- 14 tests (`test_pwa_phase15.py`): estructura y paleta del manifest; íconos resuelven con PNG válido; dimensiones; maskable full-bleed vs any redondeado; glifo con colores de marca; SW como JS con no-cache; precache del shell; guard de auth nunca cacheado; fallback offline; rutas PWA exentas del rate limit; headers de seguridad cubren rutas PWA.

### Superadmin hardening (Fase 16)
- **La suspensión de una empresa se aplica EN CADA request autenticado**, no solo en login: `deps._assert_company_active(db, user)` se llama desde `get_current_user` (403 "Empresa suspendida o cerrada" para usuarios de empresa no activa). Un JWT vigente de un tenant suspendido deja de funcionar de inmediato; la reactivación (suspended→active) restaura el acceso sin emitir sesión nueva. El superadmin global (`company_id=None`) nunca se bloquea por su empresa.
- El bloqueo también cubre el camino de entrada: `_check_credentials` (login y 2FA) y el endpoint `/refresh` llaman a `_assert_company_active` → un tenant suspendido no puede ni volver a autenticarse.
- El endpoint público de solicitudes ya filtraba `Company.status == active` → 404 uniforme (no se filtra si el token existe pero la empresa está suspendida/cerrada).
- **Nuevos endpoints superadmin** (`app/routers/users.py`): `PATCH /api/superadmin/companies/{company_id}/status` (cuerpo `CompanyStatusUpdate`; auditoría `superadmin.company_status_changed` con detail `"{old}→{new}"` usando `.value` del enum — NO el repr `CompanyStatus.active`; 404 si no existe), `GET /api/superadmin/users` (visión global, filtro opcional `company_id`, esquema `SuperUserOut` con `company_name`), `GET /api/superadmin/metrics` (esquema `PlatformMetrics`: companies_total/by_status, users_total/active, loans_total/by_status — conteos con `func.count()`, sin datos de negocio).
- Esquemas nuevos en `app/schemas.py`: `CompanyStatusUpdate` (field_validator contra `CompanyStatus`), `SuperUserOut`, `PlatformMetrics`.
- 13 tests (`test_superadmin_phase16.py`): suspensión bloquea acceso autenticado de inmediato (403); reactivación restaura sin sesión nueva; closed bloquea; suspensión bloquea enlace público de solicitudes (404); superadmin nunca se bloquea a sí mismo; endpoints superadmin rechazan no-superadmin (403) y exigen auth (401); empresa inexistente → 404; valor inválido → 422; transición auditada con detail exacto; listado global de usuarios con filtro; consistencia de métricas; métricas reflejan suspensión.
- **Bug de test descubierto y corregido** (no de la app): el helper `_set_status(client, super_token, ...)` internamente hacía `_headers(super_token)` → `f"Bearer {token}"`, pero las llamadas pasaban `hs` (un dict ya construido). El f-string convertía el dict en la cadena `"Bearer {'Authorization': 'Bearer eyJ...'}"` → HTTPBearer aceptaba el prefijo, `jwt.decode` recibía el repr del dict → DecodeError → 401. El servidor 401 con "Token inválido o expirado" aunque el MISMO token decodificaba OK en el proceso del test. Lección: instrumentar el branch `except` de `deps.py` (repr de la credencial recibida) fue lo que reveló la causa; los helpers de test que aceptan tokens y helpers que aceptan headers deben tener tipos/ nombres distintos para evitar este cruce silenzioso.

### Auth / Seguridad (Fase 2)
- JWT + refresh tokens (SHA-256 en BD); bcrypt rounds=12; TOTP 2FA manual; login 2FA devuelve `access_token=""` + `requires_2fa=True`; lockout 5 fallos/15 min (423).
- `Permission` enum incluye `loan_read`, `loan_write`, `loan_approve`, `loan_restructure`, `payment_register`, `collection_manage`, etc.
- Matriz `ROLE_PERMISSIONS` inmutable por deploy.

### Seguridad / Auditoría (Fase 17)
- **Inmutabilidad de auditoría a nivel ORM**: `event.listen(AuditLog, "before_update"/"before_delete")` lanza `RuntimeError` — la tabla es append-only incluso si algún código futuro intenta mutarla. Solo `deps.audit` escribe; no hay endpoints UPDATE/DELETE.
- Router `GET /api/audit/logs` (RBAC `audit_read`: company_admin y auditor): filtros `company_id` (solo superadmin puede filtrar por empresa ajena; los demás se fuerzan a su company_id), `actor_id`, `entity`, `entity_id`, `action` (prefijo exacto), `date_from`/`date_to` (inclusivo sobre la fecha UTC de `created_at`); paginado `limit` (≤200)/`offset`; orden `created_at.desc()`. `actor_email` se enriquece con bulk query sobre `User`. **Leer auditoría NO genera entradas** (evita recursión).
- **Headers de seguridad** en TODA respuesta vía middleware HTTP en `create_app()`: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`; `Strict-Transport-Security: max-age=31536000; includeSubDomains` SOLO cuando `settings.environment == "production"` (se lee en cada request; los tests mutan `app.config.settings.environment` para verificarlo).
- **Orden real de middlewares en Starlette** (verificado empíricamente): el middleware agregado ÚLTIMO queda como capa MÁS EXTERIOR. Por eso `security_headers_middleware` se define DESPUÉS de `rate_limit_middleware` en `main.py`: los headers de seguridad cubren también las respuestas 429 (verificado en test con `limiter.per_minute=2`).
- Rate limiting global por IP (`limiter._hits` dict en memoria; para producción Redis vía docker-compose ya preparado).
- Login con email desconocido → 401 uniforme y entrada de auditoría `auth.login_failed` con actor/company NULL (no se filtra qué emails existen).
- Cambio de contraseña revoca TODOS los refresh tokens del usuario (verificado: el refresh viejo queda 401).
- 12 tests (`test_security_phase17.py`): guard ORM (UPDATE/DELETE → RuntimeError, fila intacta tras rollback), RBAC audit_read, filtros entity/actor/action/fechas, paginación/orden, no-recursión de lecturas, aislamiento cross-company + visión global del superadmin, headers presentes, HSTS solo en production, headers en 429, login fantasma auditado con NULL, revocación por cambio de contraseña.

### Frontend / UI (Fase 3)
- **Stack**: React 18 + TypeScript + Vite 5 + Tailwind 3 + react-router-dom 6 en `frontend/`. Build de producción verificado (`tsc -b && vite build`): 270 KB JS / 77 KB gzip.
- **Tokens de color Tailwind** (no usar hex crudos en páginas): `navy=#10243A, brand=#2563EB, mint=#10B981, paper=#F5F7FA, ink=#1E293B, slate2=#64748B, danger=#DC2626`. Iconos SVG propios (`components/icons.tsx`), nunca emojis.
- **Dinero como string** de extremo a extremo: `api/types.ts` espeja el contrato Pydantic con dinero/tasas en `string`; `format.ts` formatea con aritmética de dígitos enteros (sin float) y `isValidMoneyInput` valida `^\d+(\.\d{1,6})?$` antes de enviar.
- **RBAC espejo solo UX** (`auth/rbac.ts`): el menú y los guards filtran por rol, pero el backend es la fuente de verdad; un 403 se muestra como error. `useAuth()` del AuthContext expone `can(perm)` e `isSuperadmin`.
- **Cliente HTTP** (`api/client.ts`): reintent UNA vez ante 401 con refresh single-flight, excepto las rutas de credenciales (`/api/auth/login`, `/api/auth/2fa/login`, `/api/auth/register-company`) que nunca reintentan. Tokens en localStorage `fp_access`/`fp_refresh`; pérdida de sesión notifica vía `onSessionLost`.
- **Proxy Vite dev**: `/api`, `/sw.js`, `/manifest.webmanifest`, `/icons` → `http://127.0.0.1:8000` (mismo origen, service worker PWA en scope raíz). Smoke test end-to-end verificado: registro 201, login 200, RBAC 403 en `/api/superadmin/*` para company_admin.
- **Hooks**: `useFetch<T>(path|null)` con abort + guard de epoch (path null = sin request); `useAction()` para mutaciones (busy/error/ok/reset/run). Los guards de formulario validan localmente y llaman `action.reset()` para silenciar el error obsoleto.
- **Primitivos UI** (`components/ui.tsx`): `Button({variant: primary|secondary|ghost|danger|success, busy})` — SIN prop `size`; `Badge({value})` con mapa de colores por estado; `Modal({title, onClose, wide})`; `Table/Td`, `Card`, `PageHeader`, `Field/Input/Select/Textarea`, `ErrorBox/OkBox`, `Spinner`, `EmptyState`, `MoneyCell`.
- **Rutas** (`App.tsx`): públicas `/login` y `/apply/:token` (formulario público de solicitud, sin auth; la moneda la fija el backend desde Company); el resto autenticado bajo `RequireAuth` + `Layout`; `/platform` solo superadmin; catch-all → `/`.
- **Patrones de página**: búsqueda con debounce 250 ms vía `useEffect`; Dashboard degrada con elegancia según permisos (tarjetas de cartera/cobranzas ocultas en 403); guards de identidad: `cedula` exige nombre+apellidos, `rnc` exige razón social (el backend lo aplica; el formulario guía).
- **PATCH de usuarios usa query params** (`?active=`, `?role=`), no body — espeja el contrato del router; el backend rechaza crear superadmin y degradar al último company_admin activo (la UI deshabilita esas acciones sobre la propia fila).
- **2FA en Settings** en dos pasos: `POST /api/auth/2fa/enable/start {password}` → `{secret, provisioning_uri}` (se muestra el secreto Base32 con botón de copiado), luego `confirm {password, totp_code}` (6 dígitos). Cambio de contraseña revoca todas las sesiones → la UI fuerza logout y redirige a `/login`.

### Pruebas integrales (Fase 18)
- **Archivo único** `backend/tests/test_e2e_phase18.py` (9 tests): cada test es un journey de negocio completo que atraviesa varios routers usando solo los contratos públicos que consume el frontend. Helpers module-local (convención del repo); de `conftest` solo se importan `_unique_email` y `auth_header`.
- **Correcciones de contrato detectadas por los E2E** (el backend ya estaba correcto; los E2E fijan el comportamiento):
  1. `POST /api/public/applications/{token}` valida el body ANTES del token: body inválido → 422 aunque el token sea falso; el 404 por token inexistente solo se alcanza con body válido.
  2. `POST /api/applications/{id}/approve` y `/reject` exigen body `ApplicationDecisionIn` (notas opcionales): sin body → 422.
  3. `POST /api/loans` con `client_id` de otra empresa → 404 (no 403: no se revela la existencia del recurso ajeno). Mismo patrón para lecturas cruzadas.
  4. El endpoint `/api/loans/{id}/status` devuelve el estado del motor en MAYÚSCULAS (ACTIVE/OVERDUE/PAID_OFF) mientras la entidad usa minúsculas; los E2E nunca los confunden.
  5. `PATCH /api/users/{id}` con `?role=` degradando al último company_admin activo → 400; desactivar la propia cuenta está permitido (200) — la guarda protege el ROL, no la actividad.
  6. Reporte portfolio `current_balance` baja solo por la porción de CAPITAL de los pagos (asignación interés-primero): pago de 8884.88 sobre primera cuota reduce el saldo 7884.88, no 8884.88.
- **Matriz RBAC verificada en endpoints reales**: company_admin no puede crear superadmin (422, validator); manager aprueba préstamos pero no escribe contabilidad (403); credit_officer registra pagos pero no aprueba (403); cashier solo lectura de clientes + pagos; collector gestiona casos pero no crea clientes; accountant escribe contabilidad pero no registra pagos (403); auditor lee auditoría/trial-balance pero no escribe (403); rol client sin permisos de negocio (403 en todo); investor solo lectura de inversiones.
- **Cobranza**: caso sobre préstamo no moroso → 409; caso duplicado abierto → 409; `PATCH ?status=resolved` y luego `/resolve` explícito → 409 (idempotencia por estado); tras resolver, la fila de mora muestra `open_case_id=None` y el summary `open_cases` baja a 0.
- **Contabilidad**: asientos automáticos (`loan_disbursement`, `payment`) presentes en el libro; trial balance Σ débito == Σ crédito; plan sembrado 1100/1200/1300/2100/4100/4200/5100; manual descuadrado → 422, cuadrado → 201 con `source="manual"`.
- **Aislamiento multiempresa**: listados, reportes y auditoría nunca cruzan empresas; no-superadmin forzado a su propia `company_id` en `/api/audit/logs`.
- **Consistencia de reportes**: portfolio totals cuadran con la suma de préstamos (principal 200000, total_paid reflecta pagos); monthly-flow: desemboros del mes de `approved_at` == 200000, cobros del mes de `payment_date`; aging detecta mora de cuotas impagas.
- **Suite completa: 207 passed / 0 failed** (198 anteriores + 9 E2E).

### Producción / despliegue (Fase 19)
- **Mismo origen por diseño**: el backend sirve el SPA compilado; no hay segundo servicio web ni CORS. `_mount_frontend()` en `app/main.py` monta `/assets` con `StaticFiles` y registra un catch-all `/{full_path:path}` (todos los métodos) que devuelve `index.html` solo para GET/HEAD sin extensión de archivo y no-/api; con cualquier otro método (POST/PUT/PATCH/DELETE/OPTIONS) o ruta /api/* desconocida mantiene el 404 JSON estándar, igual que antes del fallback SPA. El catch-all se registra DESPUÉS de los routers, por lo que las rutas PWA (`/sw.js`, `/manifest.webmanifest`, `/icons/*`) y la API ganan.
- **Autodetección del build**: `_resolve_static_dir()` busca `FP_STATIC_DIR` explícito y si no `<repo>/frontend/dist` (parents[2] de app/main.py). Si el build no existe, el backend queda solo-API (comportamiento histórico) — los tests de despliegue se saltan con `skipif` en ese caso.
- **CORS vacío por defecto** (`cors_origins: str = ""` en Settings): el despliegue mismo origen no emite ningún header `Access-Control-Allow-Origin`. Solo se fija `FP_CORS_ORIGINS` (lista CSV, sin comodín) si el frontend vive en otro origen. `"".split(",")` producía `[""]`, por lo que se filtran las entradas vacías antes de pasarlo a `CORSMiddleware`.
- **Infraestructura**: `docker-compose.yml` (postgres:16-alpine con healthcheck + volumen `pgdata`; backend con healthcheck sobre `/api/health`, usuario no-root, un solo worker de uvicorn porque el rate limiter es in-memory por proceso). `backend/Dockerfile` multi-stage: `node:22-alpine` compila el SPA → `python:3.12-slim` sirve API+dist en `/app/frontend/dist` (exactamente lo que autodetecta `_resolve_static_dir`). `.dockerignore` evita node_modules/dist/.env en el contexto.
- **Driver PostgreSQL**: `backend/requirements-prod.txt` (`psycopg[binary]`) separado de `requirements.txt` para no contaminar el entorno de desarrollo/tests con SQLite.
- **Configuración**: `.env.example` documenta todas las variables FP_ (secret_key, database_url, cors, bootstrap superadmin, static_dir). `docs/DEPLOYMENT.md` detalla las dos opciones de despliegue (compose y sin Docker) y las comprobaciones post-despliegue.
- **Bug corregido**: `frontend/index.html` enlazaba el favicon a `/icons/any-192`, nombre inexistente en el router PWA (404). Corregido a `/icons/icon-192.png` y rebuild del dist.
- **Tests**: `backend/tests/test_deployment_phase19.py` (6 tests): raíz y fallback SPA sirven index.html; 404 de API/archivos sigue siendo JSON; assets con hash se sirven con su content-type; CORS ausente por defecto; `FP_CORS_ORIGINS` habilita orígenes explícitos. **Suite completa: 213 passed / 0 failed** (207 anteriores + 6 despliegue).

### CI continuo (Fase 20)
- **`.github/workflows/ci.yml`** con tres jobs: `backend` (pytest 213 pruebas en matriz Python 3.12/3.13/3.14, con caché pip sobre `backend/requirements.txt`), `frontend` (Node 22, `npm ci` + `npm run build` que ejecuta `tsc -b && vite build`, artefacto `frontend-dist` subido 7 días) y `docker` (construye la imagen de producción y hace smoke test HTTP contra el contenedor real: `/api/health`, SPA en `/`, 404 JSON en `/api/*` desconocido y login del superadmin bootstrap). Se dispara en push a cualquier rama, PRs y `workflow_dispatch`; `concurrency` cancela ejecuciones obsoletas de la misma ref.
- **Fix de permisos en `backend/Dockerfile`**: el usuario no-root `finanza` se crea ANTES de los COPY (con `--chown=finanza:finanza` en app y dist). Sin esto, un `docker run` sin `FP_DATABASE_URL` (SQLite por defecto → `/app/backend/finanza.db`) fallaba con PermissionError porque `/app/backend` era root:root.
- **Badge de CI en el README**: el remote `origin` es https://github.com/jasonliriano/Finanza-Pro.git (público, rama por defecto `master`); el badge apunta al workflow `ci.yml`. Helper de credenciales git en modo `store` (~/.git-credentials) para pushes sin interacción.
- **CI validado en producción**: primer run completo en GitHub Actions (commit 9aae4df) con los 5 jobs en verde: Backend 3.12/3.13/3.14, Frontend Node 22 e Imagen Docker + smoke test. El propio CI atrapó un bug real de empaquetado: `email-validator` (requerido por `EmailStr` de pydantic) no estaba declarado en `requirements.txt`; corregido en 9aae4df.

### Producción NAS + bugfix superadmin (Fase 22)
- **Despliegue vivo**: stack desplegado en TrueNAS SCALE 25.10.8 (Docker 28.3.1, Compose v2.38.1) en `truenas_admin@100.101.103.78`. Fuente en `/mnt/App_Pool/finanza-pro` (el pool `tank` tenía 0 GB libres; docker root vive en App_Pool con 85G). Contenedores `finanza-pro-backend-1` (puerto 8000) + `finanza-pro-db-1` (postgres:16-alpine) con healthchecks. Build de la imagen ON NAS (`docker compose up -d --build`, 42s sin OOM). Secretos generados con `secrets.token_urlsafe` y guardados fuera del repo en `~/.config/finanza-pro/nas-credentials.env` (perms 600).
- **Script de despliegue idempotente** (`/tmp/opencode/nas_deploy.py`): tarball del repo (excluye .git, node_modules, dist, caches, DBs) → SFTP → extracción → `.env` en el NAS (perms 600) → compose up. Sin sshpass: todo vía paramiko; sudo con `echo pass | sudo -S -p ''` (el usuario no está en el grupo docker).
- **Bug real de producción atrapado en smoke test**: el superadmin global (`company_id=None`) recibía 500 (NotNullViolation) en los 6 endpoints que insertaban filas con `company_id=user.company_id` sin guard: GET/POST `/api/accounting/accounts`, POST `/api/accounting/entries`, GET `/api/accounting/trial-balance`, POST `/api/clients`, POST `/api/investments`. Los flujos que primero hacen lookup company-scoped (POST /api/loans, /api/collections/cases, colaterales, solicitudes) ya devolvían 404 limpio y quedan como están.
- **Fix**: guard `deps.ensure_company(user)` en los 6 sitios → 400 "Esta operación requiere una empresa asignada" (mismo patrón que ya existía en otros writes). Tests de regresión `backend/tests/test_superadmin_scoping.py` (9 pruebas: 6× 400 superadmin, 2× 404 limpio en flujos con lookup previo, 1 control positivo de flujo de empresa normal). **Suite completa: 222 passed / 0 failed** (213 anteriores + 9 regresión). Smoke test post-repliegue en producción: todo OK.
- **Convención de tests de regresión**: bodies válidos para pydantic antes del guard; `uuid.uuid4().hex` (32 chars, no `str(uuid4())` con guiones que excede `max_length=32` de los schemas).

### Registro como app de TrueNAS (Apps UI) — post Fase 22
- **Problema**: el stack desplegado con `docker compose` crudo no aparece en "Aplicaciones" de la UI del NAS; solo en Docker → Containers. Causa raíz: el framework de Apps de TrueNAS no conoce despliegues externos. El precedente visible (`inventario-facil`) es una **Custom App** (`custom_app: true`, chart "custom-app").
- **Mecanismo hallado** (leyendo el middleware en el NAS): `midclt call app.create` con `{"app_name": "finanza-pro", "custom_app": true, "custom_compose_config_string": "<YAML>"}`. El middleware valida el nombre (`^[a-z]([-a-z0-9]*[a-z0-9])?$`, máx 40), genera el registro en `/mnt/.ix-apps/app_configs/finanza-pro/` (`metadata.yaml` + `versions/1.0.0/{app.yaml,user_config.yaml}`), añade la entrada al `/mnt/.ix-apps/user_config.yaml` del middleware y lanza el compose con prefijo `ix-` en los nombres de contenedores.
- **Resultado**: `finanza-pro` aparece en Apps con `state: RUNNING`, `custom_app: True`, `human_version: 1.0.0_custom` — idéntico en todos los campos a `inventario-facil`. Contenedores `ix-finanza-pro-backend-1` (puerto 8000) + `ix-finanza-pro-db-1` (postgres:16-alpine), ambos healthy, restart policy `unless-stopped` (arrancan con el NAS).
- **Compose de la app**: secretos inline en el YAML (el framework de apps no usa `.env`); imagen del backend `finanza-pro-backend:latest` construida localmente en el NAS (no hay push a registro — a diferencia de inventario-facil que usa ghcr.io). El stack crudo anterior (`finanza-pro_pgdata`, 11 MB de datos de smoke test) queda huérfano; el volumen nuevo es `ix-finanza-pro_pgdata`.
- **Script**: `/tmp/opencode/nas_register_app.py` (payload JSON con secretos → SFTP /tmp → `app.create` → verificación). Para futuras actualizaciones: sincronizar fuente a `/mnt/App_Pool/finanza-pro`, rebuild de la imagen en el NAS y restart de la app desde la UI o `midclt call app.restart`.

### Auditoría integral (Fase 23)
Auditoría completa por prioridad (P0 seguridad → P1 PWA → P2 bugs → P3 UX → P4 limpieza). Alcance y criterios en `/home/lsd/.opencode/plan/finanza-pro-fase23.md`.

- **P0 Seguridad (commit `8a28eeb`)**: fail-fast de secretos de ejemplo en `production` (`config.py`; tests usan `FP_ENVIRONMENT=test`); rate limiter con evicción LRU/TTL y saneo de `X-Forwarded-For`; CSP + Permissions-Policy; carrera de aprobación resuelta con `with_for_update` + `IntegrityError`→409; lockout TOTP en memoria por usuario+IP (sin cambio de esquema); `as_of` inválido → 422; motor tolera `payment_date=None`.
- **P1 PWA real (commit `c0dee40`)**: SW v2 servido desde el backend (`/sw.js`, fuente única de verdad), precache del shell SPA, navegación network-first con respaldo offline, purga de caché de API al cerrar sesión/cambiar de cuenta (mensaje `fp:clear-api-cache`), registro solo en builds de producción, metadatos PWA en `index.html`. 7 tests en `test_pwa_phase23.py`.
- **P2 Bugs funcionales (commit `47becc1`)**: filtro `q` de Auditoría conectado; paginación con header `X-Total-Count` en 9 endpoints (`deps.set_total_count` neutraliza order/limit/offset del subquery) + 9 tests `test_total_count_*`; `ensure_chart` + backfill idempotente del plan de cuentas; contabilidad: GET de solo lectura (sin escrituras) y N+1 de asientos resuelto; `_validate_assignee` (422 si el cobrador asignado no es usuario activo de la empresa); soft-delete de garantías (`"deleted"` en `Collateral.status`). Frontend: `isValidMoneyInput` (mismo `_DECIMAL_RE` que el backend), búsqueda con debounce 250 ms/mínimo 2 caracteres, `useFetch` limpia `data` al cambiar de ruta y en error.
- **P3 UX/intuición**: dark mode real en todas las páginas (`useTheme`, estrategia `class`, clave `fp_theme`, toggle en Layout); enums crudos traducidos al español (`ENUM_LABELS`/`enumLabel` en ui.tsx, roles vía `ROLE_VALUES`); `Modal` accesible (role/aria-modal/Escape/focus trap/scroll lock) + `useConfirm`/`ConfirmModal` reemplazan todos los `window.confirm`; notificaciones con rutas navegables por entidad (`ENTITY_ROUTES`) y etiquetas de tipo (`KIND_LABELS`); conteos "N de M" en listados paginados; menú móvil cierra al navegar; tour de onboarding in-app (`OnboardingTour.tsx`, spotlight de 5 pasos, clave `fp_tour_done`, botón de ayuda para relanzar); guía de usuario completa en español (`docs/GUIA_USUARIO.md`, matriz de roles derivada de `ROLE_PERMISSIONS`).
- **P4 Limpieza**: `today()` duplicado → `format.ts`; iconos sin usar eliminados (IconExternal, IconRefresh, IconEye); `AuthContext` unificado a tipos `LoginResponse`/`TokenPair` (adiós literales mágicos `'fp_refresh'`, ahora `getRefreshToken()`/`REFRESH_KEY` exportado); selects nativos de Cobranzas → componente `Select`; ESLint 9 + `eslint-plugin-react-hooks` (`npm run lint`, 0 problemas; el tipado estricto ya lo cubre tsconfig).
- **Decisión vigente**: el email de usuario permanece único GLOBAL entre empresas (decisión del usuario; documentado en la guía).
- **Tests**: 252 passed (222 de la Fase 22 + 8 P0 + 7 P1 + 15 P2 en `test_phase23.py`). Build frontend verde con tsconfig strict.

### Doble puerto: portal cliente + panel proveedor (Fase 24)
Alcance y criterios en `/home/lsd/.opencode/plan/finanza-pro-fase24-dual-port.md`.

- **Dos puertos reales, un codebase**: `VITE_PORTAL=client|provider` elige el modo de build; scripts `dev:client` (:3001) y `dev:provider` (:3002) con proxy Vite a :8000 (sin CORS en dev). El panel proveedor conserva TODO el panel admin existente + la nueva página de configuración financiera; el portal cliente es una superficie mínima (registro por código, simulador, solicitud, "mis préstamos").
- **Modelos nuevos (sin ALTER)**: `CompanyFinancialSettings` (1:1 con Company: default_method, default_round_strategy, default_periodicity, fixed_rate_pct, late_fee_daily_rate_pct, grace_days) e `InviteCode` (código inalterable `secrets.token_urlsafe(24)`, company_id, max_uses, uses, expires_at, is_active).
- **Config financiera SOLO del proveedor**: vive exclusivamente en el panel (`GET/PUT /api/settings/financial`, guard directo de rol `company_admin` — el superadmin global se excluye porque su company_id es NULL). El cliente nunca ve ni configura método/tasa/periodicidad: `LoanTermsIn` exige términos explícitos en el formulario del proveedor (pre-cargado desde GET /api/settings/financial, con override por préstamo permitido); `terms_snapshot` inmutable sigue siendo la fuente única de verdad.
- **Pre-carga en aprobación**: `applications.py approve` inyecta grace_days/late_fee_daily_rate_pct/round_strategy desde la configuración financiera de la empresa (las solicitudes no llevan esos campos).
- **Portal del cliente**: `POST /api/portal/register` (código de invitación → cuenta rol `client`; orden de validación: código desconocido 404 genérico, revocado 403, expirado 410, agotado 409, empresa inactiva 403, email duplicado 409; el código se bloquea con FOR UPDATE antes de incrementarlo). `POST /api/portal/applications`, `GET /api/portal/my-loans` (+X-Total-Count), `GET /api/portal/my-loans/{loan_id}`, `POST /api/portal/simulate` (el cliente solo introduce monto y plazo; tasa y condiciones las aporta el servidor).
- **Vínculo portal User ↔ Client sin DDL**: cadena derivada por email — las solicitudes del portal fuerzan `application.email = user.email` server-side; "mis préstamos" se deriva en lectura (`loan_applications.email == user.email` + aislamiento de company_id → `application.client_id` → loans). Funciona para ambas vías de creación de cuenta (auto-registro con código y creación manual por la empresa).
- **Login unificado**: `/api/auth/login` es agnóstico de rol — los clientes del portal se autentican por el mismo endpoint; el registro del portal emite tokens con el mismo patrón `_issue_tokens` (rota refresh: revoca activo, crea nuevo 14 días, resetea failed_logins, marca last_login_at).
- **Permisos**: `Permission.portal_read/portal_write` en `rbac.py`; rol `client` solo tiene esos dos (los endpoints del portal filtran SIEMPRE por el usuario autenticado). Espejo en `frontend/src/auth/rbac.ts`.
- **Superadmin bootstrap**: defaults nuevos `jasonliriano11@gmail.com` / `mikejason1118` (`config.py`). `_deactivate_legacy_superadmin` en startup desactiva `superadmin@finanza.pro` de forma idempotente SOLO si el bootstrap configurado difiere del legacy Y existe ≥1 superadmin activo distinto (salvaguarda anti lockout). El fail-fast de producción sigue exigiendo override de contraseña débil.
- **Dinero/tasas como strings decimales** en todos los contratos nuevos (patrón `_DECIMAL_RE`); el motor sigue Decimal-only, sin float. El frontend formatea con `format.ts` (aritmética entera sobre dígitos).
- **Auditoría**: acciones `settings.financial_updated`, `invite_code.created`, `invite_code.revoked`, `portal.registered`, `application.submitted`.
- **Tests**: 267 passed (252 anteriores + 15 Fase 24 en `test_phase24.py`). Convención: comparar dinero/tasas con `Decimal(...) ==` (el motor cuantiza a 6 decimales).

## Correcciones realizadas
1. `LineStatus` convertido a `Enum` puro en `types.py` (estados por identidad).
2. `mora.py:45` gate de flat_fee corregido.
3. Método alemán: resto mayoritario en centavos enteros (sin deriva de redondeo).
4. `LoanTerms.__post_init__`: coerción de strings→enums (incluido `round_strategy`).
5. `PaymentOut.amount`: validator `mode="before"` Decimal→str.
6. Test `test_partial_payment_leaves_lines_partially_paid`: pago 1000 → 1500.
7. Test `test_payment_flow_lifecycle`: referencia de cuota francesa corregida de 8884.87 → 8884.88 (verificado con prec=50 que 8884.878867… redondea a 8884.88 HALF_UP; el valor 8884.87 era truncamiento, no redondeo).
8. Tests de email usan `@example.com` (email-validator rechaza dominios reservados como `test.local`).
9. `product_name` exige `min_length=2` en `LoanCreate`; tests usan "XP".
10. Router de préstamos fija `payment_date` en cada `PaymentEvent`.
11. Settlement endpoint usa `_rebuild_view` para incluir pagos.
12. Estado del archivo temporal `tests/test_dbg.py`: eliminado.
13. Fase 17: orden de middlewares invertido respecto a la suposición inicial — Starlette `insert(0)` cada middleware en la pila, así que el DEFINIDO ÚLTIMO es la capa MÁS EXTERIOR. `security_headers_middleware` debe definirse después de `rate_limit_middleware` para que los headers cubran las respuestas 429 (falló el test hasta corregirlo).
14. Fase 17: `test_audit_log_immutable_orm_guard` depende de la fixture `client` (es la que crea las tablas vía startup); sin ella la BD no tiene la tabla `audit_logs`.
15. Fase 13: aserción de `overdue_amount` en cash-position corregida (con la cuota 1 pagada, al 2026-06-01 hay 3 líneas vencidas = 26654.64, no 4). El scratch `tests/test_debug_phase13.py` fue integrado en `tests/test_reports_phase13.py` y eliminado.

## Entorno
- Python 3.14.4 del sistema; dependencias con `pip3 install --user --break-system-packages`.
- Node 22.22.1; frontend en `frontend/` (`npm install` ya ejecutado). Dev: `cd frontend && npm run dev:client` (portal cliente en :3001) o `npm run dev:provider` (panel proveedor en :3002); ambos con proxy a la API en :8000. Build: `npm run build`.
- Ejecutar tests backend: `cd backend && python3 -m pytest tests/ -q -p no:warnings`.
- **Estado actual: 267 passed / 0 failed** (auth 8, aislamiento 11, clientes 5, motor 43, préstamos 10, cobranzas 8, solicitudes 10, garantías 9, contratos PDF 5, contabilidad 9, inversionistas 9, reportes Fase 13: 15, seguridad Fase 17: 12, notificaciones Fase 14: 12, PWA Fase 15: 14, superadmin Fase 16: 13, E2E integrales Fase 18: 9, despliegue Fase 19: 6, regresión superadmin Fase 22: 9, auditoría Fase 23: 30 en `test_phase23.py`+`test_pwa_phase23.py`, Fase 24: 15 en `test_phase24.py`). Frontend: build de producción limpio (`tsc -b` strict + Vite) y `npm run lint` (ESLint react-hooks) sin problemas.
