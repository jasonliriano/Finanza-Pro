"""Fase 6: préstamos — ciclo de vida, pagos, reestructuración y aislamiento."""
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


def _make_loan(client, h: dict, cid: str, terms: dict | None = None,
               product: str = "Préstamo test") -> dict:
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": product,
        "terms": terms or _french_terms()})
    assert r.status_code == 201, r.text
    return r.json()


def test_loan_create_pending_flow(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    assert loan["status"] == "pending"
    assert loan["terms"]["principal"] == "100000.00"
    assert loan["terms"]["installments"] == 12
    assert loan["approved_at"] is None

    # Listado y detalle.
    r = client.get("/api/loans", headers=h)
    assert r.status_code == 200
    assert any(l["id"] == loan["id"] for l in r.json())

    r = client.get("/api/loans", headers=h, params={"status": "pending"})
    assert all(l["status"] == "pending" for l in r.json())

    r = client.get(f"/api/loans/{loan['id']}", headers=h)
    assert r.status_code == 200

    # PATCH solo metadatos.
    r = client.patch(f"/api/loans/{loan['id']}", headers=h,
                     json={"product_name": "Renombrado", "notes": "n/a"})
    assert r.status_code == 200
    assert r.json()["product_name"] == "Renombrado"


def test_loan_requires_client_in_company(client, company_a, company_b):
    ha, hb = _headers(company_a["access_token"]), _headers(company_b["access_token"])
    cid_b = _create_client(client, hb, doc="002-0000001-2")
    r = client.post("/api/loans", headers=ha, json={
        "client_id": cid_b, "product_name": "XP", "terms": _french_terms()})
    assert r.status_code == 404


def test_loan_invalid_terms_rejected(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    bad = _french_terms()
    bad["installments"] = 0
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "XP", "terms": bad})
    assert r.status_code == 422
    bad = _french_terms()
    bad["method"] = "magic"
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "XP", "terms": bad})
    assert r.status_code == 422


def test_loan_approval_requires_permission(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)

    # company_admin aprueba → active.
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    assert r.status_code == 200
    assert r.json()["status"] == "active"
    assert r.json()["approved_by"] is not None

    # Doble aprobación → 409.
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    assert r.status_code == 409

    # credit_officer tiene loan_write pero NO loan_approve.
    r = client.post("/api/users", headers=h, json={
        "email": _unique_email("officer"), "password": "Secreta123!",
        "full_name": "Oficial", "role": "credit_officer"})
    assert r.status_code == 201, r.text
    r = client.post("/api/auth/login", json={
        "email": _unique_email("officer"), "password": "Secreta123!"})
    assert r.status_code == 200, r.text
    ho = _headers(r.json()["access_token"])
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=ho)
    assert r.status_code == 403
    # Pero sí puede crear préstamos (loan_write).
    r2 = client.post("/api/loans", headers=ho, json={
        "client_id": cid, "product_name": "Del oficial",
        "terms": _french_terms()})
    assert r2.status_code == 201


def test_payment_flow_lifecycle(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    assert client.post(f"/api/loans/{loan['id']}/approve",
                       headers=h).status_code == 200

    # Pago parcial: exactamente la cuota 1 del sistema francés.
    # P=100000, 1% mensual, n=12 → pmt exacto 8884.878867… → 8884.88 HALF_UP.
    r = client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "8884.88", "payment_date": "2026-01-31",
        "method": "cash"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]

    r = client.get(f"/api/loans/{loan['id']}/status", headers=h)
    assert r.status_code == 200
    st = r.json()
    assert st["status"] in ("ACTIVE", "OVERDUE")
    assert Decimal(st["total_paid"]) == Decimal("8884.88")
    assert Decimal(st["current_balance"]) < Decimal("100000")
    assert st["paid_lines"] >= 1

    # Pago total → préstamo liquidado.
    r = client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "200000", "payment_date": "2026-12-31"})
    assert r.status_code == 201
    r = client.get(f"/api/loans/{loan['id']}", headers=h)
    assert r.json()["status"] == "paid_off"
    assert r.json()["closed_at"] is not None

    # Tras liquidar no se aceptan más pagos.
    r = client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "1", "payment_date": "2027-01-01"})
    assert r.status_code == 409
    # Ni cambios de metadatos.
    r = client.patch(f"/api/loans/{loan['id']}", headers=h,
                     json={"product_name": "Otro"})
    assert r.status_code == 409


def test_payment_on_pending_loan_rejected(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    r = client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "100", "payment_date": "2026-01-15"})
    assert r.status_code == 409


def test_cashier_can_register_payment_not_create_loan(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    client.post(f"/api/loans/{loan['id']}/approve", headers=h)

    r = client.post("/api/users", headers=h, json={
        "email": _unique_email("caja"), "password": "Secreta123!",
        "full_name": "Cajera", "role": "cashier"})
    assert r.status_code == 201
    r = client.post("/api/auth/login", json={
        "email": _unique_email("caja"), "password": "Secreta123!"})
    hc = _headers(r.json()["access_token"])

    # cashier: lectura sí, creación no, pago sí.
    assert client.get("/api/loans", headers=hc).status_code == 200
    assert client.post("/api/loans", headers=hc, json={
        "client_id": cid, "product_name": "XP",
        "terms": _french_terms()}).status_code == 403
    assert client.post(f"/api/loans/{loan['id']}/payments", headers=hc,
                       json={"amount": "500", "payment_date": "2026-02-01"}
                       ).status_code == 201


def test_loan_isolated_between_companies(client, company_a, company_b):
    ha, hb = _headers(company_a["access_token"]), _headers(company_b["access_token"])
    cid_a = _create_client(client, ha, doc="003-0000001-3")
    loan = _make_loan(client, ha, cid_a)
    # B no ve ni accede al préstamo de A.
    assert client.get(f"/api/loans/{loan['id']}", headers=hb).status_code == 404
    assert client.get(f"/api/loans/{loan['id']}/status", headers=hb).status_code == 404
    r = client.get("/api/loans", headers=hb)
    assert all(l["id"] != loan["id"] for l in r.json())


def test_restructure_requires_active_loan(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    # Pendiente → 409.
    r = client.post(f"/api/loans/{loan['id']}/restructure", headers=h,
                    json={"strategy": "reduce_installments"})
    assert r.status_code == 409

    client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    # Pago grande → reestructurar reduce cuotas.
    client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "90000", "payment_date": "2026-01-31"})
    r = client.post(f"/api/loans/{loan['id']}/restructure", headers=h,
                    json={"strategy": "reduce_installments"})
    assert r.status_code == 200, r.text
    assert r.json()["terms"]["installments"] < 12

    # credit_officer sin loan_restructure → 403.
    r = client.post("/api/users", headers=h, json={
        "email": _unique_email("officer2"), "password": "Secreta123!",
        "full_name": "Oficial", "role": "credit_officer"})
    assert r.status_code == 201
    r = client.post("/api/auth/login", json={
        "email": _unique_email("officer2"), "password": "Secreta123!"})
    ho = _headers(r.json()["access_token"])
    r = client.post(f"/api/loans/{loan['id']}/restructure", headers=ho,
                    json={"strategy": "reduce_payment"})
    assert r.status_code == 403


def test_early_settlement_endpoint(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    client.post(f"/api/loans/{loan['id']}/approve", headers=h)

    r = client.get(f"/api/loans/{loan['id']}/settlement", headers=h)
    assert r.status_code == 200
    s = r.json()
    assert Decimal(s["capital_balance"]) == Decimal("100000")
    assert Decimal(s["total_payoff"]) == (
        Decimal(s["capital_balance"]) + Decimal(s["interest_pending"]))

    # Con pago parcial, el saldo de capital baja.
    client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "8884.87", "payment_date": "2026-01-31"})
    r = client.get(f"/api/loans/{loan['id']}/settlement", headers=h)
    assert Decimal(r.json()["capital_balance"]) < Decimal("100000")