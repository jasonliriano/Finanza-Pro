"""Fase 11: contabilidad de doble partida — asientos automáticos, manuales,
balance de comprobación, RBAC y aislamiento entre empresas."""
from __future__ import annotations

import uuid

from tests.conftest import auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _create_client(client, h: dict) -> str:
    r = client.post("/api/clients", headers=h, json={
        "document_type": "cedula",
        "document_number": f"{uuid.uuid4().int % 10**11:011d}",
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


def _make_approved_loan(client, h: dict) -> dict:
    """Crea un préstamo francés y lo aprueba (queda activo)."""
    cid = _create_client(client, h)
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "Préstamo contable",
        "terms": _french_terms()})
    assert r.status_code == 201, r.text
    loan = r.json()
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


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


def test_chart_seeded_on_registration(client, company_a):
    """Fase 23: el plan contable se siembra al registrar la empresa,
    no bajo demanda en el GET (los GET contables son de solo lectura)."""
    h = _headers(company_a["access_token"])
    r = client.get("/api/accounting/accounts", headers=h)
    assert r.status_code == 200, r.text
    codes = {a["code"] for a in r.json()}
    assert codes >= {"1100", "1200", "4100", "4200", "2100"}


def test_disbursement_entry_on_approval(client, company_a):
    """Aprobar un préstamo genera asiento: debe CxC 1200 / haber Caja 1100."""
    h = _headers(company_a["access_token"])
    loan = _make_approved_loan(client, h)

    r = client.get("/api/accounting/entries", headers=h,
                   params={"loan_id": loan["id"], "source": "loan_disbursement"})
    assert r.status_code == 200, r.text
    entries = r.json()
    assert len(entries) == 1
    entry = entries[0]
    assert entry["source"] == "loan_disbursement"
    assert entry["loan_id"] == loan["id"]
    by_code = {ln["account_code"]: ln for ln in entry["lines"]}
    assert by_code["1200"]["debit"] == "100000.00"
    assert by_code["1200"]["credit"] == "0.00"
    assert by_code["1100"]["credit"] == "100000.00"
    assert by_code["1100"]["debit"] == "0.00"


def test_payment_entry_on_register(client, company_a):
    """Registrar un pago genera asiento cuadrado: debe Caja el total;
    abonos a intereses (4100) y capital (1200) según el delta del motor."""
    h = _headers(company_a["access_token"])
    loan = _make_approved_loan(client, h)

    r = client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "8884.88", "payment_date": "2026-02-01",
        "method": "cash"})
    assert r.status_code == 201, r.text

    r = client.get("/api/accounting/entries", headers=h,
                   params={"loan_id": loan["id"], "source": "payment"})
    assert r.status_code == 200, r.text
    entries = r.json()
    assert len(entries) == 1
    entry = entries[0]
    # El asiento cuadra: Σdebe == Σhaber.
    total_debit = sum(float(ln["debit"]) for ln in entry["lines"])
    total_credit = sum(float(ln["credit"]) for ln in entry["lines"])
    assert abs(total_debit - total_credit) < 0.005
    # Caja (1100) recibe el total cobrado.
    caja = [ln for ln in entry["lines"] if ln["account_code"] == "1100"]
    assert len(caja) == 1
    assert caja[0]["debit"] == "8884.88"
    # Intereses (4100) y capital (1200) se abonan.
    codes = {ln["account_code"] for ln in entry["lines"]}
    assert "4100" in codes and "1200" in codes


def test_trial_balance_balances(client, company_a):
    """El balance de comprobación cuadra tras desembolso y cobros."""
    h = _headers(company_a["access_token"])
    loan = _make_approved_loan(client, h)
    client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "8884.88", "payment_date": "2026-02-01",
        "method": "cash"})

    r = client.get("/api/accounting/trial-balance", headers=h)
    assert r.status_code == 200, r.text
    rows = r.json()
    total_debit = sum(float(x["debit"]) for x in rows)
    total_credit = sum(float(x["credit"]) for x in rows)
    assert abs(total_debit - total_credit) < 0.005
    # CxC (1200) debe quedar con saldo deudor neto (100000 - 7884.88).
    cxC = next(x for x in rows if x["code"] == "1200")
    assert float(cxC["balance"]) == 92115.12


def test_manual_entry_unbalanced_rejected(client, company_a):
    """Asiento manual descuadrado → 422."""
    h = _headers(company_a["access_token"])
    r = client.post("/api/accounting/entries", headers=h, json={
        "entry_date": "2026-01-15", "description": "Asiento descuadrado",
        "lines": [
            {"account_code": "1100", "debit": "100", "credit": "0"},
            {"account_code": "4100", "debit": "0", "credit": "90"},
        ]})
    assert r.status_code == 422


def test_manual_entry_balanced_ok(client, company_a):
    """Asiento manual cuadrado → 201 y visible en el libro."""
    h = _headers(company_a["access_token"])
    r = client.post("/api/accounting/entries", headers=h, json={
        "entry_date": "2026-01-15", "description": "Ajuste de operación",
        "lines": [
            {"account_code": "5100", "debit": "500", "credit": "0",
             "memo": "gasto"},
            {"account_code": "1100", "debit": "0", "credit": "500"},
        ]})
    assert r.status_code == 201, r.text
    entry = r.json()
    assert entry["source"] == "manual"
    assert len(entry["lines"]) == 2


def test_account_duplicate_code_409(client, company_a):
    """Código de cuenta duplicado → 409."""
    h = _headers(company_a["access_token"])
    body = {"code": "9999", "name": "Cuenta propia", "type": "expense"}
    r = client.post("/api/accounting/accounts", headers=h, json=body)
    assert r.status_code == 201, r.text
    r = client.post("/api/accounting/accounts", headers=h, json=body)
    assert r.status_code == 409


def test_rbac_accounting_permissions(client, company_a):
    """cashier sin permisos contables → 403; accountant lectura+escritura;
    auditor solo lectura."""
    h = _headers(company_a["access_token"])
    # Sembrar datos con el admin.
    loan = _make_approved_loan(client, h)
    client.post(f"/api/loans/{loan['id']}/payments", headers=h, json={
        "amount": "8884.88", "payment_date": "2026-02-01",
        "method": "cash"})

    cashier = _create_user(client, h, "cashier")
    r = client.get("/api/accounting/entries", headers=_headers(cashier))
    assert r.status_code == 403

    accountant = _create_user(client, h, "accountant")
    r = client.get("/api/accounting/entries", headers=_headers(accountant))
    assert r.status_code == 200
    r = client.post("/api/accounting/entries", headers=_headers(accountant),
                    json={
                        "entry_date": "2026-02-01",
                        "description": "Asiento del contador",
                        "lines": [
                            {"account_code": "5100", "debit": "100",
                             "credit": "0"},
                            {"account_code": "1100", "debit": "0",
                             "credit": "100"},
                        ]})
    assert r.status_code == 201, r.text

    auditor = _create_user(client, h, "auditor")
    r = client.get("/api/accounting/entries", headers=_headers(auditor))
    assert r.status_code == 200
    r = client.post("/api/accounting/entries", headers=_headers(auditor),
                    json={
                        "entry_date": "2026-02-01",
                        "description": "Intento de auditor",
                        "lines": [
                            {"account_code": "5100", "debit": "1",
                             "credit": "0"},
                            {"account_code": "1100", "debit": "0",
                             "credit": "1"},
                        ]})
    assert r.status_code == 403


def test_accounting_isolation_between_companies(client, company_a,
                                                 company_b):
    """La empresa B no ve los asientos de la empresa A."""
    ha = _headers(company_a["access_token"])
    hb = _headers(company_b["access_token"])
    loan = _make_approved_loan(client, ha)

    r = client.get("/api/accounting/entries", headers=hb)
    assert r.status_code == 200
    assert r.json() == []
    # Acceso directo al asiento ajeno → 404.
    entries_a = client.get("/api/accounting/entries", headers=ha).json()
    assert entries_a
    r = client.get(f"/api/accounting/entries/{entries_a[0]['id']}",
                   headers=hb)
    assert r.status_code == 404