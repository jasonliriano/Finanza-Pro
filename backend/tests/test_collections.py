"""Fase 7: cobranzas — mora derivada del motor y casos de cobranza."""
from __future__ import annotations

from decimal import Decimal

from tests.conftest import _unique_email, auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _create_client(client, h: dict, doc: str = "001-0000001-1") -> str:
    r = client.post("/api/clients", headers=h, json={
        "document_type": "cedula", "document_number": doc,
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


def _make_active_loan(client, h: dict, cid: str,
                      terms: dict | None = None) -> dict:
    """Crea y aprueba un préstamo francés (queda activo)."""
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "Préstamo mora",
        "terms": terms or _french_terms()})
    assert r.status_code == 201, r.text
    loan = r.json()
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _login(client, email: str, password: str = "Secreta123!") -> str:
    r = client.post("/api/auth/login", json={
        "email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _add_user(client, h: dict, role: str, prefix: str) -> str:
    email = _unique_email(prefix)
    r = client.post("/api/users", headers=h, json={
        "email": email, "password": "Secreta123!",
        "full_name": f"Usuario {role}", "role": role})
    assert r.status_code == 201, r.text
    return _login(client, email)


def test_delinquent_empty_when_no_loans(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.get("/api/collections/delinquent", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == []
    r = client.get("/api/collections/summary", headers=h)
    assert r.status_code == 200
    s = r.json()
    assert s["delinquent_loans"] == 0
    assert Decimal(s["total_overdue_amount"]) == Decimal(0)
    assert s["open_cases"] == 0


def test_delinquent_after_missed_payments(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_active_loan(client, h, cid)

    r = client.get("/api/collections/delinquent", headers=h)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    row = rows[0]
    assert row["loan_id"] == loan["id"]
    assert row["client_name"] == "Ana Gómez"
    assert row["open_case_id"] is None
    # Con as_of=None el motor marca todas las líneas impagas como vencidas.
    assert int(row["overdue_lines"]) == 12
    assert Decimal(row["overdue_amount"]) > 0
    assert row["max_days_overdue"] == 0

    r = client.get("/api/collections/summary", headers=h)
    s = r.json()
    assert s["delinquent_loans"] == 1
    assert Decimal(s["total_overdue_amount"]) == Decimal(row["overdue_amount"])
    assert s["open_cases"] == 0


def test_delinquent_resolved_when_paid_off(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_active_loan(client, h, cid)

    # Pagar las 12 cuotas francesas liquida la cartera → ya no hay mora.
    for _ in range(12):
        r = client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
            "amount": "8884.88", "payment_date": "2026-06-15"})
        assert r.status_code == 201, r.text
    r = client.get(f"/api/loans/{loan['id']}", headers=h)
    assert r.json()["status"] == "paid_off"

    r = client.get("/api/collections/delinquent", headers=h)
    assert r.json() == []
    r = client.get("/api/collections/summary", headers=h)
    assert r.json()["delinquent_loans"] == 0


def test_case_lifecycle_open_update_resolve(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_active_loan(client, h, cid)

    # Abrir caso.
    r = client.post("/api/collections/cases", headers=h, json={
        "loan_id": loan["id"], "priority": "high",
        "notes": "Cliente promete pago", "promise_to_pay_date": "2026-02-15"})
    assert r.status_code == 201, r.text
    case = r.json()
    assert case["status"] == "open"
    assert case["priority"] == "high"
    assert case["loan_id"] == loan["id"]
    case_id = case["id"]

    # Caso duplicado abierto → 409.
    r = client.post("/api/collections/cases", headers=h,
                    json={"loan_id": loan["id"]})
    assert r.status_code == 409

    # El listado de mora ahora referencia el caso abierto.
    rows = client.get("/api/collections/delinquent", headers=h).json()
    assert rows[0]["open_case_id"] == case_id

    # Resumen cuenta el caso abierto.
    s = client.get("/api/collections/summary", headers=h).json()
    assert s["open_cases"] == 1

    # Actualizar prioridad y notas.
    r = client.patch(f"/api/collections/cases/{case_id}", headers=h,
                     json={"priority": "critical", "notes": "Escalado"})
    assert r.status_code == 200, r.text
    assert r.json()["priority"] == "critical"
    assert r.json()["notes"] == "Escalado"

    # Resolver.
    r = client.post(f"/api/collections/cases/{case_id}/resolve", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "resolved"
    assert r.json()["resolved_by"] == company_a.get("admin_user_id") or \
        r.json()["resolved_by"] is not None

    # Resolver de nuevo → 409.
    r = client.post(f"/api/collections/cases/{case_id}/resolve", headers=h)
    assert r.status_code == 409

    # Con el caso resuelto, el préstamo sigue en mora pero sin caso abierto.
    rows = client.get("/api/collections/delinquent", headers=h).json()
    assert rows[0]["open_case_id"] is None
    s = client.get("/api/collections/summary", headers=h).json()
    assert s["open_cases"] == 0


def test_case_on_non_delinquent_loan_409(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    # Préstamo pendiente (sin aprobar): no genera mora.
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "Pendiente",
        "terms": _french_terms()})
    assert r.status_code == 201
    loan_id = r.json()["id"]
    r = client.post("/api/collections/cases", headers=h,
                    json={"loan_id": loan_id})
    assert r.status_code == 409


def test_case_unknown_loan_404(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.post("/api/collections/cases", headers=h,
                    json={"loan_id": "noexiste"})
    assert r.status_code == 404


def test_rbac_collections(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    _make_active_loan(client, h, cid)

    # cashier tiene loan_read pero NO collection_manage.
    tc = _add_user(client, h, "cashier", "cashier-coll")
    hc = _headers(tc)
    r = client.get("/api/collections/delinquent", headers=hc)
    assert r.status_code == 200  # puede ver mora
    r = client.post("/api/collections/cases", headers=hc,
                    json={"loan_id": "x"})
    assert r.status_code == 403  # no puede abrir casos
    r = client.get("/api/collections/cases", headers=hc)
    assert r.status_code == 403

    # collector tiene collection_manage: puede abrir casos.
    tcol = _add_user(client, h, "collector", "collector-coll")
    hcol = _headers(tcol)
    # Necesita el loan_id real: lo saca del listado de mora.
    rows = client.get("/api/collections/delinquent", headers=hcol).json()
    assert len(rows) >= 1
    # Fase 23: assigned_to debe ser un usuario activo real de la empresa
    # (antes el placeholder "me" pasaba por falta de validación).
    users = client.get("/api/users", headers=h,
                       params={"limit": 200}).json()
    col_id = next(u["id"] for u in users if u["role"] == "collector")
    r = client.post("/api/collections/cases", headers=hcol,
                    json={"loan_id": rows[0]["loan_id"],
                          "assigned_to": col_id})
    assert r.status_code == 201, r.text


def test_isolation_collections(client, company_a, company_b):
    ha = _headers(company_a["access_token"])
    hb = _headers(company_b["access_token"])
    cid_a = _create_client(client, ha, doc="001-0000002-1")
    loan_a = _make_active_loan(client, ha, cid_a)

    # Empresa B no ve mora ni casos de A.
    rows = client.get("/api/collections/delinquent", headers=hb).json()
    assert all(r["loan_id"] != loan_a["id"] for r in rows)
    cases = client.get("/api/collections/cases", headers=hb).json()
    assert all(c["company_id"] != company_a["company_id"] for c in cases)

    # Caso de A no es accesible con token de B (404, no 403).
    r = client.post("/api/collections/cases", headers=ha,
                    json={"loan_id": loan_a["id"]})
    assert r.status_code == 201
    case_id = r.json()["id"]
    r = client.patch(f"/api/collections/cases/{case_id}", headers=hb,
                     json={"priority": "low"})
    assert r.status_code == 404
