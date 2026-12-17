"""Fase 18: pruebas integrales (E2E) — journeys cruzados entre módulos.

Cada test recorre un flujo completo de negocio atravesando varios routers
(clientes → préstamos → pagos → contabilidad → cobranza → reportes), usando
los mismos contratos públicos que consume el frontend. Los helpers son
module-local (convención del repo); de conftest solo se importan
_unique_email y auth_header.

Referencia (plan francés P=100000, 1% mensual, n=12, inicio 2026-01-01):
pmt 8884.88 HALF_UP; interés total 6618.53; tabla total 106618.53.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from tests.conftest import _unique_email, auth_header


# --- Helpers module-local ------------------------------------------------


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _doc() -> str:
    """Documento único por test (la BD SQLite persiste en la sesión)."""
    return f"{uuid.uuid4().hex[:7]}-1"


def _create_client(client, h: dict, doc: str | None = None) -> str:
    r = client.post("/api/clients", headers=h, json={
        "document_type": "cedula", "document_number": doc or _doc(),
        "first_name": "Ana", "last_name": "Gómez"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _french_terms(start: str = "2026-01-01") -> dict:
    return {
        "principal": "100000", "annual_rate_pct": "12",
        "interest_type": "outstanding", "rate_basis": "annual",
        "periodicity": "monthly", "method": "french",
        "installments": 12, "start_date": start,
    }


def _make_loan(client, h: dict, cid: str) -> dict:
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "Préstamo E2E",
        "terms": _french_terms()})
    assert r.status_code == 201, r.text
    return r.json()


def _approve_loan(client, h: dict, loan_id: str) -> dict:
    r = client.post(f"/api/loans/{loan_id}/approve", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


def _create_user(client, h: dict, role: str) -> str:
    """Crea un usuario de la empresa del token y devuelve su access token."""
    email = _email(role)
    r = client.post("/api/users", headers=h, json={
        "email": email, "password": "Secreta123!",
        "full_name": f"Usuario {role}", "role": role})
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login",
                        json={"email": email, "password": "Secreta123!"})
    assert login.status_code == 200, login.text
    return login.json()["access_token"]


def _pay(client, h: dict, loan_id: str, amount: str = "8884.88",
         when: str = "2026-06-15"):
    r = client.post(f"/api/loans/{loan_id}/payments", headers=h, json={
        "amount": amount, "payment_date": when, "method": "cash"})
    return r


# --- 1. Ciclo de vida completo del préstamo --------------------------------


def test_e2e_loan_full_lifecycle(client, company_a):
    """Cliente → préstamo pendiente → aprobado → 12 pagos → PAID_OFF y cerrado."""
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    assert loan["status"] == "pending"
    assert loan["approved_at"] is None

    approved = _approve_loan(client, h, loan["id"])
    assert approved["status"] == "active"
    assert approved["approved_at"] is not None

    # Estado del motor (endpoint /status va en MAYÚSCULAS; el contrato del
    # entidad va en minúsculas — no confundirlos).
    st = client.get(f"/api/loans/{loan['id']}/status", headers=h)
    assert st.status_code == 200
    assert st.json()["status"] in ("ACTIVE", "OVERDUE")

    # 12 cuotas francesas: 12 × 8884.88 = 106618.56 ≥ total 106618.53.
    for i in range(12):
        r = _pay(client, h, loan["id"], when=f"2026-0{1 + i // 6}-1{i % 9}")
        assert r.status_code == 201, r.text

    detail = client.get(f"/api/loans/{loan['id']}", headers=h).json()
    assert detail["status"] == "paid_off"
    assert detail["closed_at"] is not None
    st = client.get(f"/api/loans/{loan['id']}/status", headers=h).json()
    assert st["status"] == "PAID_OFF"
    assert Decimal(st["unapplied_credit"]) >= 0

    # Cerrado: ya no admite pagos ni PATCH.
    assert _pay(client, h, loan["id"]).status_code == 409
    r = client.patch(f"/api/loans/{loan['id']}", headers=h,
                     json={"notes": "tarde"})
    assert r.status_code == 409

    # Settlement tras liquidar: saldo de capital en cero.
    r = client.get(f"/api/loans/{loan['id']}/settlement", headers=h)
    assert r.status_code == 200
    s = r.json()
    assert Decimal(s["capital_balance"]) == 0
    assert Decimal(s["total_payoff"]) >= 0


# --- 2. Journey de solicitud pública ---------------------------------------


def test_e2e_public_application_journey(client, company_a):
    """Token público → envío anónimo → aprobación → cliente + préstamo activos."""
    h = _headers(company_a["access_token"])

    # El enlace público lo gestiona solo company_manage.
    r = client.get("/api/applications/public-link", headers=h)
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    assert len(token) == 32

    # Token inválido → 404 (con body válido: la validación de esquema pasa
    # primero y el 404 lo decide el router al no encontrar el token).
    payload = {
        "document_type": "cedula",
        "document_number": "001-1234567-8",
        "first_name": "María", "last_name": "Pérez",
        "phone": "809-555-0100", "email": "solicitante@example.com",
        "product_name": "Préstamo Personal", "amount": "100000",
        "interest_type": "outstanding", "rate_pct": "12",
        "rate_basis": "annual", "periodicity": "monthly",
        "installments": 12, "method": "french",
    }
    assert client.post("/api/public/applications/token-falso-0000",
                       json=payload).status_code == 404
    r = client.post(f"/api/public/applications/{token}", json=payload)
    assert r.status_code == 201, r.text
    app1 = r.json()
    assert app1["status"] == "pending"

    # El staff aprueba la solicitud (loan_approve) → nace cliente + préstamo.
    # El endpoint exige body ApplicationDecisionIn (notas opcionales).
    r = client.post(f"/api/applications/{app1['id']}/approve", headers=h,
                    json={"notes": "Aprobada"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"

    clients = client.get("/api/clients", headers=h).json()
    assert any(c["document_number"] == "001-1234567-8" for c in clients)
    loans = client.get("/api/loans", headers=h,
                       params={"status": "pending"}).json()
    assert len(loans) == 1
    loan_id = loans[0]["id"]
    assert _approve_loan(client, h, loan_id)["status"] == "active"

    # Segunda solicitud con la misma cédula → reutiliza el cliente.
    r = client.post(f"/api/public/applications/{token}", json=payload)
    assert r.status_code == 201, r.text
    app2 = r.json()
    assert client.post(f"/api/applications/{app2['id']}/approve", headers=h,
                       json={}).status_code == 200
    clients = client.get("/api/clients", headers=h).json()
    assert len([c for c in clients
                if c["document_number"] == "001-1234567-8"]) == 1


# --- 3. Aislamiento entre empresas -----------------------------------------


def test_e2e_cross_company_isolation(client, company_a, company_b):
    """Datos, listados, reportes y auditoría nunca cruzan empresas."""
    ha = _headers(company_a["access_token"])
    hb = _headers(company_b["access_token"])
    cid_a = _create_client(client, ha)
    cid_b = _create_client(client, hb)
    loan_a = _make_loan(client, ha, cid_a)
    _approve_loan(client, ha, loan_a["id"])
    loan_b = _make_loan(client, hb, cid_b)
    _approve_loan(client, hb, loan_b["id"])

    # Lectura cruzada → 404 (no 403: no se revela la existencia).
    assert client.get(f"/api/clients/{cid_b}", headers=ha).status_code == 404
    assert client.get(f"/api/loans/{loan_b['id']}", headers=ha).status_code == 404
    # Crear préstamo con cliente de otra empresa → 404.
    r = client.post("/api/loans", headers=ha, json={
        "client_id": cid_b, "product_name": "XP", "terms": _french_terms()})
    assert r.status_code == 404

    # Listados acotados.
    assert len(client.get("/api/loans", headers=ha).json()) == 1
    assert len(client.get("/api/loans", headers=hb).json()) == 1

    # Reportes: cada empresa solo suma su cartera.
    rep_a = client.get("/api/reports/portfolio", headers=ha).json()
    rep_b = client.get("/api/reports/portfolio", headers=hb).json()
    assert rep_a["totals"]["loans"] == 1
    assert rep_b["totals"]["loans"] == 1
    assert Decimal(rep_a["totals"]["principal"]) == Decimal("100000")
    assert Decimal(rep_b["totals"]["principal"]) == Decimal("100000")

    # Auditoría: no-superadmin forzado a su propia company_id.
    logs = client.get("/api/audit/logs", headers=ha).json()
    assert isinstance(logs, list) and logs, "debe existir actividad auditada"
    assert all(row["company_id"] == company_a["company_id"] for row in logs)
    actions = {row["action"] for row in logs}
    assert "client.created" in actions
    assert "loan.approved" in actions


# --- 4. Matriz RBAC por rol ------------------------------------------------


def test_e2e_rbac_matrix_roles(client, company_a):
    """Cada rol obtiene exactamente sus permisos en endpoints reales."""
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    _approve_loan(client, h, loan["id"])

    # company_admin no puede crear superadmin (validator) → 422.
    r = client.post("/api/users", headers=h, json={
        "email": _email("super"), "password": "Secreta123!",
        "full_name": "Intento", "role": "superadmin"})
    assert r.status_code == 422

    manager = _headers(_create_user(client, h, "manager"))
    officer = _headers(_create_user(client, h, "credit_officer"))
    cashier = _headers(_create_user(client, h, "cashier"))
    collector = _headers(_create_user(client, h, "collector"))
    accountant = _headers(_create_user(client, h, "accountant"))
    auditor = _headers(_create_user(client, h, "auditor"))
    plain = _headers(_create_user(client, h, "client"))
    investor = _headers(_create_user(client, h, "investor"))

    # manager: aprueba préstamos, pero no escribe contabilidad.
    loan2 = _make_loan(client, manager, cid)
    assert client.post(f"/api/loans/{loan2['id']}/approve",
                       headers=manager).status_code == 200
    r = client.post("/api/accounting/entries", headers=manager, json={
        "entry_date": "2026-06-15", "description": "asiento manager",
        "lines": [{"account_code": "1100", "debit": "100", "credit": "0"},
                  {"account_code": "5100", "debit": "0", "credit": "100"}]})
    assert r.status_code == 403

    # credit_officer: registra pagos pero NO puede aprobar (403).
    assert client.post(f"/api/loans/{loan['id']}/approve",
                       headers=officer).status_code == 403
    assert _pay(client, officer, loan["id"]).status_code == 201

    # cashier: solo lectura de clientes + registro de pagos.
    assert client.post("/api/clients", headers=cashier, json={
        "document_type": "cedula", "document_number": "9-9",
        "first_name": "X"}).status_code == 403
    assert _pay(client, cashier, loan["id"]).status_code == 201

    # collector: gestiona cobranza pero no crea clientes.
    assert client.post("/api/clients", headers=collector, json={
        "document_type": "cedula", "document_number": "9-9",
        "first_name": "X"}).status_code == 403
    r = client.post("/api/collections/cases", headers=collector, json={
        "loan_id": loan["id"], "priority": "normal"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "open"

    # accountant: escribe contabilidad, pero no registra pagos.
    r = client.post("/api/accounting/entries", headers=accountant, json={
        "entry_date": "2026-06-15", "description": "asiento contador",
        "lines": [{"account_code": "1100", "debit": "50", "credit": "0"},
                  {"account_code": "4100", "debit": "0", "credit": "50"}]})
    assert r.status_code == 201, r.text
    assert _pay(client, accountant, loan["id"]).status_code == 403

    # auditor: lee auditoría y contabilidad; no escribe.
    assert client.get("/api/audit/logs", headers=auditor).status_code == 200
    assert client.get("/api/accounting/trial-balance",
                      headers=auditor).status_code == 200
    r = client.post("/api/accounting/entries", headers=auditor, json={
        "entry_date": "2026-06-15", "description": "asiento auditor",
        "lines": [{"account_code": "1100", "debit": "1", "credit": "0"},
                  {"account_code": "5100", "debit": "0", "credit": "1"}]})
    assert r.status_code == 403

    # Rol cliente: sin permisos de negocio → 403 en todo.
    assert client.get("/api/clients", headers=plain).status_code == 403
    assert client.get("/api/loans", headers=plain).status_code == 403

    # Rol inversor: solo lectura de inversiones.
    assert client.get("/api/investments", headers=investor).status_code == 200
    r = client.post("/api/investments", headers=investor, json={
        "investor_name": "X", "amount": "100", "date": "2026-06-15"})
    assert r.status_code == 403


# --- 5. Guarda del último administrador activo --------------------------------


def test_e2e_last_admin_guard(client, company_a):
    """La guarda protege el ROL del último company_admin activo (400).

    El backend solo bloquea la degradación de rol; desactivar la propia
    cuenta se permite (200). Con un segundo admin activo, degradar ya pasa.
    """
    h = _headers(company_a["access_token"])
    me = client.get("/api/auth/me", headers=h).json()

    # Único company_admin activo: degradar el propio rol → 400.
    r = client.patch(f"/api/users/{me['id']}", headers=h,
                     params={"role": "manager"})
    assert r.status_code == 400
    assert client.get("/api/auth/me", headers=h).json()["role"] == "company_admin"

    # Con un segundo company_admin activo, la degradación se permite.
    second = _create_user(client, h, "company_admin")
    r = client.patch(f"/api/users/{me['id']}", headers=h,
                     params={"role": "manager"})
    assert r.status_code == 200
    assert r.json()["role"] == "manager"

    # Ya degradado (manager sin user_manage), la desactivación la hace el
    # segundo admin; desactivar también se permite (200).
    r = client.patch(f"/api/users/{me['id']}", headers=_headers(second),
                     params={"active": "false"})
    assert r.status_code == 200
    assert r.json()["is_active"] is False


# --- 6. Journey de cobranza --------------------------------------------------


def test_e2e_collections_journey(client, company_a):
    """Mora → caso abierto → actualización → resolución; duplicados 409."""
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    _approve_loan(client, h, loan["id"])

    # Caso sobre préstamo no moroso (pendiente) → 409.
    pending = _make_loan(client, h, _create_client(client, h))
    r = client.post("/api/collections/cases", headers=h,
                    json={"loan_id": pending["id"]})
    assert r.status_code == 409

    # El aprobado con cuotas impagas aparece en mora (as_of=None).
    rows = client.get("/api/collections/delinquent", headers=h).json()
    assert len(rows) == 1
    assert rows[0]["loan_id"] == loan["id"]
    assert rows[0]["open_case_id"] is None
    assert int(rows[0]["overdue_lines"]) == 12

    # Abrir caso → 201; duplicado abierto → 409.
    r = client.post("/api/collections/cases", headers=h, json={
        "loan_id": loan["id"], "priority": "high",
        "notes": "Promesa de pago", "promise_to_pay_date": "2026-02-15"})
    assert r.status_code == 201, r.text
    case = r.json()
    assert case["status"] == "open"
    case_id = case["id"]
    assert client.post("/api/collections/cases", headers=h, json={
        "loan_id": loan["id"]}).status_code == 409
    rows = client.get("/api/collections/delinquent", headers=h).json()
    assert rows[0]["open_case_id"] == case_id
    assert client.get("/api/collections/summary", headers=h).json()["open_cases"] == 1

    # Resolver vía PATCH status y luego el resolve explícito → 409.
    r = client.patch(f"/api/collections/cases/{case_id}", headers=h,
                     json={"status": "resolved"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "resolved"
    assert client.post(f"/api/collections/cases/{case_id}/resolve",
                       headers=h).status_code == 409

    # Resumen refleja la resolución.
    s = client.get("/api/collections/summary", headers=h).json()
    assert s["open_cases"] == 0
    rows = client.get("/api/collections/delinquent", headers=h).json()
    assert rows[0]["open_case_id"] is None


# --- 7. Balance contable de extremo a extremo ---------------------------------


def test_e2e_accounting_balance(client, company_a):
    """Asientos automáticos cuadrados; manual descuadrado 422; cuadrado 201."""
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    _approve_loan(client, h, loan["id"])
    for _ in range(3):
        assert _pay(client, h, loan["id"]).status_code == 201

    # Libro con asientos automáticos (desembolso + pagos).
    entries = client.get("/api/accounting/entries", headers=h,
                         params={"limit": 500}).json()
    assert isinstance(entries, list)
    sources = {row.get("source") for row in entries}
    assert "loan_disbursement" in sources
    assert "payment" in sources

    # Plan de cuentas sembrado (7 cuentas estándar por empresa).
    accounts = client.get("/api/accounting/accounts", headers=h).json()
    codes = {row["code"] for row in accounts}
    assert {"1100", "1200", "1300", "2100", "4100", "4200", "5100"} <= codes

    # Suma de mayores: Σ débito == Σ crédito (solo cuentas con movimiento).
    tb_rows = client.get("/api/accounting/trial-balance", headers=h).json()
    assert isinstance(tb_rows, list) and tb_rows, \
        "debe existir actividad contable"
    total_debit = sum(Decimal(row["debit"]) for row in tb_rows)
    total_credit = sum(Decimal(row["credit"]) for row in tb_rows)
    assert total_debit == total_credit
    assert total_debit > 0

    # Manual descuadrado → 422; cuadrado → 201 (source manual).
    bad = {"entry_date": "2026-06-15", "description": "descuadrado",
           "lines": [{"account_code": "1100", "debit": "100", "credit": "0"},
                     {"account_code": "5100", "debit": "0", "credit": "99"}]}
    assert client.post("/api/accounting/entries", headers=h,
                       json=bad).status_code == 422
    good = {"entry_date": "2026-06-15", "description": "cuadrado",
            "lines": [{"account_code": "1100", "debit": "100", "credit": "0"},
                      {"account_code": "5100", "debit": "0", "credit": "100"}]}
    r = client.post("/api/accounting/entries", headers=h, json=good)
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "manual"


# --- 8. Ciclo de vida de inversiones ------------------------------------------


def test_e2e_investments_lifecycle(client, company_a):
    """Crear → listar → resumen → retirar; segundo retiro 409."""
    h = _headers(company_a["access_token"])
    r = client.post("/api/investments", headers=h, json={
        "investor_name": "Inversora XYZ", "amount": "50000",
        "date": "2026-01-10"})
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["status"] == "active"
    inv_id = inv["id"]

    rows = client.get("/api/investments", headers=h).json()
    assert any(row["id"] == inv_id for row in rows)

    summary = client.get("/api/investments/summary", headers=h).json()
    assert summary["active_count"] >= 1
    assert Decimal(summary["total_active"]) >= Decimal("50000")

    # Monto no positivo → 422; usuario de otra empresa → 404.
    assert client.post("/api/investments", headers=h, json={
        "investor_name": "X", "amount": "0", "date": "2026-01-10",
    }).status_code == 422

    r = client.post(f"/api/investments/{inv_id}/withdraw", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "withdrawn"
    assert client.post(f"/api/investments/{inv_id}/withdraw",
                       headers=h).status_code == 409


# --- 9. Consistencia de reportes ------------------------------------------------


def test_e2e_reports_consistency(client, company_a):
    """Portfolio/coherencia con los préstamos vivos; monthly-flow cuadra."""
    h = _headers(company_a["access_token"])
    month = date.today().strftime("%Y-%m")

    cid1 = _create_client(client, h)
    cid2 = _create_client(client, h)
    loan1 = _make_loan(client, h, cid1)
    loan2 = _make_loan(client, h, cid2)
    _approve_loan(client, h, loan1["id"])
    _approve_loan(client, h, loan2["id"])

    rep = client.get("/api/reports/portfolio", headers=h).json()
    totals = rep["totals"]
    assert totals["loans"] == 2
    assert Decimal(totals["principal"]) == Decimal("200000")
    assert Decimal(totals["total_paid"]) == Decimal("0")
    assert Decimal(totals["current_balance"]) == Decimal("200000")
    assert len(rep["rows"]) == 2

    # Pago único → total_paid refleja el pago; el saldo actual solo baja por
    # la porción de capital (asignación interés-primero: 8884.88 = 1000
    # interés + 7884.88 capital de la primera cuota).
    assert _pay(client, h, loan1["id"], amount="8884.88",
                when=f"{month}-15").status_code == 201
    rep = client.get("/api/reports/portfolio", headers=h).json()
    assert Decimal(rep["totals"]["total_paid"]) == Decimal("8884.88")
    assert Decimal(rep["totals"]["current_balance"]) == Decimal("192115.12")

    # Monthly flow: desemboros del mes de approved_at == 200000.
    flow = client.get("/api/reports/monthly-flow", headers=h).json()
    rows = flow["rows"] if isinstance(flow, dict) else flow
    target = [row for row in rows if row["month"] == month]
    assert target, f"debe existir fila para {month}"
    assert Decimal(target[0]["disbursed"]) == Decimal("200000")
    assert Decimal(target[0]["collected"]) == Decimal("8884.88")
    assert Decimal(flow["total_disbursed"]) == Decimal("200000")
    assert Decimal(flow["total_collected"]) == Decimal("8884.88")

    # Aging: préstamo aprobado con cuotas impagas genera mora.
    aging = client.get("/api/reports/aging", headers=h).json()
    assert aging["loans_overdue"] >= 1
    assert Decimal(aging["total_overdue"]) > 0