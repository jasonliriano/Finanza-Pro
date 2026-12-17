"""Fase 12: inversionistas — aportes, retiro, resumen con rendimiento
estimado (prorrata del ingreso por intereses), RBAC y aislamiento."""
from __future__ import annotations

import uuid

from tests.conftest import auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _create_user(client, h: dict, role: str) -> str:
    email = f"{role}-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/users", headers=h, json={
        "email": email, "password": "Secreta123!", "full_name": f"U {role}",
        "role": role})
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login",
                        json={"email": email, "password": "Secreta123!"})
    assert login.status_code == 200, login.text
    return login.json()["access_token"]


def _user_id_of(client, h: dict, token: str) -> str:
    r = client.get("/api/auth/me", headers=_headers(token))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _french_terms(start: str = "2026-01-01") -> dict:
    return {
        "principal": "100000", "annual_rate_pct": "12",
        "interest_type": "outstanding", "rate_basis": "annual",
        "periodicity": "monthly", "method": "french",
        "installments": 12, "start_date": start,
    }


def _approved_loan(client, h: dict) -> dict:
    r = client.post("/api/clients", headers=h, json={
        "document_type": "cedula",
        "document_number": f"{uuid.uuid4().int % 10**11:011d}",
        "first_name": "Ana", "last_name": "Gómez"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "Préstamo inversionista",
        "terms": _french_terms()})
    assert r.status_code == 201, r.text
    loan = r.json()
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_create_investment_with_user(client, company_a):
    """Aporte ligado a un usuario inversionista de la empresa."""
    h = _headers(company_a["access_token"])
    inv_token = _create_user(client, h, "investor")
    inv_id = _user_id_of(client, h, inv_token)

    r = client.post("/api/investments", headers=h, json={
        "investor_user_id": inv_id, "amount": "50000",
        "date": "2026-01-10"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["investor_user_id"] == inv_id
    assert body["investor_name"]  # completado con full_name del usuario
    assert body["amount"] == "50000.00"
    assert body["status"] == "active"


def test_create_investment_external_name(client, company_a):
    """Aporte de un inversionista externo (solo nombre)."""
    h = _headers(company_a["access_token"])
    r = client.post("/api/investments", headers=h, json={
        "investor_name": "Fondo Donante SRL", "amount": "250000.50",
        "date": "2026-01-11"})
    assert r.status_code == 201, r.text
    assert r.json()["investor_user_id"] is None
    assert r.json()["investor_name"] == "Fondo Donante SRL"
    assert r.json()["amount"] == "250000.50"


def test_create_investment_without_identity_422(client, company_a):
    """Sin investor_user_id ni investor_name → 422."""
    h = _headers(company_a["access_token"])
    r = client.post("/api/investments", headers=h, json={
        "amount": "1000", "date": "2026-01-10"})
    assert r.status_code == 422


def test_create_investment_zero_amount_422(client, company_a):
    """Aporte <= 0 → 422."""
    h = _headers(company_a["access_token"])
    r = client.post("/api/investments", headers=h, json={
        "investor_name": "X", "amount": "0", "date": "2026-01-10"})
    assert r.status_code == 422


def test_create_investment_unknown_user_404(client, company_a):
    """investor_user_id inexistente → 404."""
    h = _headers(company_a["access_token"])
    r = client.post("/api/investments", headers=h, json={
        "investor_user_id": "noexiste", "amount": "1000",
        "date": "2026-01-10"})
    assert r.status_code == 404


def test_withdraw_lifecycle(client, company_a):
    """active → withdrawn; segundo retiro → 409."""
    h = _headers(company_a["access_token"])
    r = client.post("/api/investments", headers=h, json={
        "investor_name": "Aporte Uno", "amount": "10000",
        "date": "2026-01-10"})
    assert r.status_code == 201, r.text
    inv_id = r.json()["id"]

    r = client.post(f"/api/investments/{inv_id}/withdraw", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "withdrawn"
    assert r.json()["withdrawn_by"]  # el admin que retiró

    r = client.post(f"/api/investments/{inv_id}/withdraw", headers=h)
    assert r.status_code == 409


def test_summary_pro_rata_return(client, company_a):
    """El resumen prorratea el ingreso por intereses (cuenta 4100) entre
    los capitales activos."""
    h = _headers(company_a["access_token"])
    # Generar ingreso por intereses: préstamo francés + un pago de cuota.
    loan = _approved_loan(client, h)
    r = client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "8884.88", "payment_date": "2026-02-01",
        "method": "cash"})
    assert r.status_code == 201, r.text

    # Dos aportes activos: 30000 y 10000 → proporción 3:1.
    r = client.post("/api/investments", headers=h, json={
        "investor_name": "Grande", "amount": "30000",
        "date": "2026-01-01"})
    assert r.status_code == 201, r.text
    r = client.post("/api/investments", headers=h, json={
        "investor_name": "Pequeño", "amount": "10000",
        "date": "2026-01-01"})
    assert r.status_code == 201, r.text

    r = client.get("/api/investments/summary", headers=h)
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["total_active"] == "40000.00"
    assert s["active_count"] == 2
    assert s["total_withdrawn"] == "0.00"
    # Ingreso neto por intereses = interés de la primera cuota (1000.00).
    assert s["net_interest_income"] == "1000.00"
    rows = {row["investor_name"]: row for row in s["rows"]}
    assert rows["Grande"]["active_amount"] == "30000.00"
    assert rows["Pequeño"]["active_amount"] == "10000.00"
    # Prorrata 3:1 sobre 1000 → 750 y 250.
    assert rows["Grande"]["estimated_return"] == "750.00"
    assert rows["Pequeño"]["estimated_return"] == "250.00"


def test_investor_role_sees_only_own(client, company_a):
    """El rol investor solo ve sus propios aportes (403 en gestión)."""
    h = _headers(company_a["access_token"])
    inv_token = _create_user(client, h, "investor")
    inv_id = _user_id_of(client, h, inv_token)

    # El admin registra un aporte para el inversionista y otro externo.
    r = client.post("/api/investments", headers=h, json={
        "investor_user_id": inv_id, "amount": "5000",
        "date": "2026-01-10"})
    assert r.status_code == 201, r.text
    r = client.post("/api/investments", headers=h, json={
        "investor_name": "Externo", "amount": "9000",
        "date": "2026-01-10"})
    assert r.status_code == 201, r.text

    # El inversionista solo ve el suyo.
    r = client.get("/api/investments", headers=_headers(inv_token))
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["investor_user_id"] == inv_id

    # No puede gestionar (investor_manage lo tiene solo company_admin).
    r = client.post("/api/investments", headers=_headers(inv_token), json={
        "investor_name": "Auto-aporte", "amount": "1",
        "date": "2026-01-10"})
    assert r.status_code == 403

    # El resumen del inversionista refleja solo su capital.
    r = client.get("/api/investments/summary", headers=_headers(inv_token))
    assert r.status_code == 200, r.text
    assert r.json()["total_active"] == "5000.00"


def test_investments_isolation_between_companies(client, company_a,
                                                  company_b):
    """La empresa B no ve ni alcanza los aportes de la empresa A."""
    ha = _headers(company_a["access_token"])
    hb = _headers(company_b["access_token"])
    r = client.post("/api/investments", headers=ha, json={
        "investor_name": "Aporte A", "amount": "1000",
        "date": "2026-01-10"})
    assert r.status_code == 201, r.text
    inv_id = r.json()["id"]

    r = client.get("/api/investments", headers=hb)
    assert r.status_code == 200
    assert r.json() == []
    r = client.get(f"/api/investments/{inv_id}", headers=hb)
    assert r.status_code == 404
    r = client.post(f"/api/investments/{inv_id}/withdraw", headers=hb)
    assert r.status_code == 404