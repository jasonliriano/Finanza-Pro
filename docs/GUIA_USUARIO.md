# Guía de Usuario — Finanza Pro

Bienvenido a **Finanza Pro**, la plataforma de gestión de préstamos para financieras. Esta guía explica, en español y de forma práctica, cómo funciona la aplicación: los roles, el flujo de negocio completo y cada pantalla.

---

## 1. Primeros pasos

### 1.1 Iniciar sesión
1. Abra la dirección de la aplicación en su navegador (o instale la PWA: en Chrome/Edge, use el icono "instalar" de la barra de direcciones).
2. Ingrese su **correo electrónico** y **contraseña**.
3. Si la cuenta tiene **verificación en dos pasos (TOTP)** activada, se le pedirá el código de 6 dígitos de su app autenticadora.
4. Tras 5 intentos fallidos de TOTP, la cuenta queda bloqueada temporalmente (bloqueo en memoria; se reinicia al cabo de unos minutos o al restaurar la aplicación).

### 1.2 Seguridad de la cuenta
- **Cambio de contraseña**: el sistema invalida (revoca) todas las sesiones activas al cambiarla. Vuelva a iniciar sesión en todos sus dispositivos.
- **Correo único global**: su correo de usuario es único en TODA la plataforma, no solo por empresa. No puede tener dos cuentas con el mismo email ni registrarse dos veces con el mismo correo, aunque sean empresas distintas.
- **Bloqueo de TOTP**: si ingresa mal el código 5 veces seguidas, se activa un bloqueo temporal por seguridad.

---

## 2. Roles y permisos

Cada usuario tiene un rol que determina qué puede ver y hacer. La matriz de permisos es:

| Permiso | superadmin | company_admin | manager | credit_officer | cashier | collector | accountant | auditor | client | investor |
|---|---|---|---|---|---|---|---|---|---|---|
| company:manage (gestionar la empresa) | ✅ | ✅ | — | — | — | — | — | — | — | — |
| user:manage (gestionar usuarios) | ✅ | ✅ | — | — | — | — | — | — | — | — |
| client:read (ver clientes) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | — | — |
| client:write (crear/editar clientes) | ✅ | ✅ | ✅ | ✅ | — | — | — | — | — | — |
| loan:read (ver préstamos) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | — | — |
| loan:write (crear préstamos) | ✅ | ✅ | ✅ | ✅ | — | — | — | — | — | — |
| loan:approve (aprobar préstamos) | ✅ | ✅ | ✅ | — | — | — | — | — | — | — |
| loan:restructure (reestructurar) | ✅ | ✅ | ✅ | — | — | — | — | — | — | — |
| payment:register (registrar pagos) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | — | — |
| collection:manage (gestionar cobranza) | ✅ | ✅ | ✅ | — | — | ✅ | — | — | — | — |
| accounting:read (ver contabilidad) | ✅ | ✅ | ✅ | — | — | — | ✅ | ✅ | — | — |
| accounting:write (asientos contables) | ✅ | ✅ | — | — | — | — | ✅ | — | — | — |
| investor:read (ver inversiones) | ✅ | ✅ | ✅ | — | — | — | — | — | — | ✅ |
| investor:manage (gestionar inversiones) | ✅ | ✅ | — | — | — | — | — | — | — | — |
| report:read (ver reportes) | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ | — | — |
| audit:read (ver auditoría) | ✅ | ✅ | — | — | — | — | — | ✅ | — | — |

Notas:
- **superadmin**: rol global de la plataforma. Ve y gestiona todas las empresas desde `/platform` (activar, suspender o cerrar tenants). No necesita empresa asignada.
- **company_admin**: administrador de UNA empresa. Controla todo lo interno de su empresa: usuarios, clientes, préstamos, contabilidad, inversiones.
- **manager**: similar al company_admin pero sin gestión de usuarios ni contabilidad de escritura.
- **credit_officer**: oficial de crédito. Crea y consulta clientes y préstamos, registra pagos y ve reportes. No aprueba préstamos.
- **cashier**: caja. Solo lectura de clientes/préstamos y registro de pagos.
- **collector**: cobrador. Ve clientes y préstamos en mora, gestiona casos de cobranza y registra pagos.
- **accountant**: contabilidad. Lectura de clientes/préstamos, escritura contable, reportes.
- **auditor**: solo lectura + acceso al registro de auditoría.
- **client**: rol reservado para el futuro portal del cliente (fases siguientes).
- **investor**: solo lectura de inversiones.

> El superadmin global se bootstrapa con `superadmin@finanza.pro` (contraseña inicial definida al desplegar). Cambie la contraseña tras el primer acceso.

---

## 3. Flujo de negocio completo

El ciclo de vida de un préstamo sigue este recorrido:

```
Solicitud pública → Aprobación → Desembolso → Pagos → Liquidación / Mora / Cobranza
```

### 3.1 Solicitud digital (pública)
1. Cada empresa tiene un **enlace público** de solicitud de préstamo (configurable en `/settings`).
2. El cliente potencial completa el formulario externo: monto, plazo, datos personales.
3. La solicitud entra al buzón interno en `/applications` con estado `pending`.
4. Un usuario con `loan:approve` la **aprueba** o **rechaza**. Al aprobar, el sistema crea automáticamente el **Cliente** y el **Préstamo** (estado `pending`).

### 3.2 Clientes (`/clients`)
- Cree clientes con nombre, identificación, teléfono, correo y dirección.
- El sistema valida que el correo de contacto sea coherente; la búsqueda tiene **debounce** (espera 250 ms y requiere al menos 2 caracteres) para no saturar el servidor.
- Los clientes eliminados se marcan como eliminados lógicamente (soft delete) cuando aplica.

### 3.3 Préstamos (`/loans`, `/loans/:id`)
- **Crear préstamo**: seleccione cliente, producto (definido en `/settings`), monto, plazo, tasa y fechas. El estado inicial es `pending`.
- **Aprobar** (`loan:approve`): el préstamo pasa a `active`. Se genera el **desembolso**, que crea automáticamente los asientos contables (caja/banco ↔ cartera de préstamos).
- **Registrar pagos** (`payment:register`): registre abonos parciales. El motor financiero recalcula el saldo, la mora y el estado del préstamo.
- **Liquidación** (`loan:settled`): al cubrirse el total, el préstamo queda `settled`. Se genera el asiento de cobro final.
- **Mora**: derivada del motor, no se marca manualmente. Si la fecha de pago vence y hay saldo, el préstamo pasa a `overdue`.
- **Reestructuración** (`loan:restructure`): solo para préstamos `active` u `overdue`. Permite nuevo monto/plazo/tasa; genera snapshot firmado y notificación.
- **Garantías**: agregue garantías al préstamo (vehículo, inmueble, nómina, pagaré, aval personal u otro). Ciclo de vida: `active` → `released` (liberada) o `executed` (ejecutada). La liberación pide **confirmación**.
- **Contrato PDF**: genere el contrato del préstamo desde el snapshot firmado.

### 3.4 Pagos y mora
- Cada pago registrado genera notificación `payment.registered` y asiento contable automático.
- La mora se calcula por días de atraso; el motor aplica los intereses morosos según el producto.

### 3.5 Cobranza (`/collections`)
- Los préstamos en mora aparecen en el panel de **préstamos en mora** con días de atraso y monto vencido.
- Cree un **caso de cobranza** (`collection:manage`) con prioridad (`low`/`normal`/`high`/`urgent`), notas y fecha de promise-to-pay (PTP).
- Asigne el caso a un **cobrador** (usuario activo de la empresa con rol adecuado; el backend valida el asignado y devuelve 422 si no existe).
- Registre avances del caso; el caso se cierra al liquidar el préstamo.

### 3.6 Contabilidad (`/accounting`)
- **Doble partida**: cada asiento cuadrado (débitos = créditos). El sistema genera automáticamente los asientos de desembolso y cobro.
- **Asientos manuales** (`accounting:write`): solo contables pueden crearlos. El formulario precarga las cuentas.
- **Cuentas**: catálogo de cuentas contables.
- **Balance de comprobación** (trial balance): verificación de que los totales cuadran.

### 3.7 Inversionistas (`/investments`)
- Registre **aportes** de inversionistas (con usuario del sistema o externo).
- **Retiro unidireccional**: los retiros reducen el capital; no se puede "deshacer" un retiro.
- El **rendimiento estimado** se reparte por prorrata entre inversionistas.
- El retiro genera notificación `investment.withdrawn`.

### 3.8 Reportes (`/reports`) — solo lectura
- **Portfolio**: estado del cartera (monto en riesgo, mora, etc.).
- **Aging**: antigüedad de saldos por tramos de días.
- **Monthly flow**: flujo mensual de desembolsos y cobros.
- **Income statement**: estado de resultados.
- **Cash position**: posición de caja.
- Use el filtro **fecha de referencia** (`as_of`) en aging y cash; vacío = hoy. Una fecha inválida devuelve 422.

### 3.9 Notificaciones (`/notifications`)
- Buzón personal con 7 tipos de evento: `application.submitted`, `collection.case_opened`, `investment.withdrawn`, `loan.approved`, `loan.restructured`, `loan.settled`, `payment.registered`.
- Cada notificación enlaza directamente a la entidad correspondiente (cliente → `/clients`, préstamo → `/loans/:id`, caso → `/collections`, etc.).

### 3.10 Auditoría (`/audit`)
- Registro **append-only** de acciones sensibles. Filtre por usuario, entidad, acción y rango de fechas. Solo roles con `audit:read`.

### 3.11 Usuarios (`/users`) y Empresa (`/settings`)
- `user:manage`: cree usuarios, asigne rol, active/desactive cuentas.
- `/settings`: configure los datos de la empresa, productos de préstamo y el enlace público de solicitudes.

### 3.12 Plataforma (`/platform`) — solo superadmin
- Visión global de empresas y usuarios.
- Ciclo de vida de empresa: `active` → `suspended` → `closed`. Un tenant suspendido se bloquea inmediatamente en cada request.
- Métricas globales de la plataforma.

---

## 4. Consejos de uso (UX)

- **Modo oscuro**: use el toggle de tema (☀️/🌙) en la barra superior. Su preferencia se guarda en `localStorage` (`fp_theme`) y se respeta en cada dispositivo.
- **Contadores "N de M"**: las listas paginadas muestran cuántos elementos ve de un total, para que sepa siempre si hay más.
- **Confirmaciones**: las acciones destructivas (liquidar, liberar garantía, reestructurar, eliminar) piden confirmación explícita. Ya no se usa el diálogo nativo del navegador.
- **Búsqueda eficiente**: en clientes, la búsqueda espera a que deje de escribir (250 ms) y necesita 2 caracteres antes de consultar.
- **Accesibilidad**: los modales son accesibles (Escape cierra, el foco queda atrapado dentro, se restaura al cierre).
- **PWA**: instálela como aplicación; funciona sin conexión para la shell y sincroniza al volver.

---

## 5. Solución de problemas

| Problema | Causa probable | Solución |
|---|---|---|
| "Credenciales inválidas" tras cambiar contraseña | Sesión revocada | Vuelva a iniciar sesión (el cambio de contraseña revoca sesiones). |
| Bloqueado tras varios TOTP fallidos | Rate limiting en memoria | Espere unos minutos o pida reinicio del servicio. |
| 429 Too Many Requests | Rate limiter | Espere la ventana de tiempo indicada en el header `Retry-After`. |
| 422 al asignar cobrador | El usuario no existe o no es activo en la empresa | Verifique que el cobrador esté activo en `/users`. |
| Empresa suspendida/cerrada | Ciclo de vida en `/platform` | El superadmin debe reactivarla. |
| El dinero muestra decimales raros | Regla de oro: dinero como string decimal | La UI formatea con `fmtMoney`; nunca use float en cálculos. |

---

*Finanza Pro — Gestión de préstamos para financieras. Versión de esta guía: Fase 23 (P3 UX).*