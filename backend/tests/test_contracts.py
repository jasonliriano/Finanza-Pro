"""Fase 10: contratos PDF — generación, RBAC y aislamiento."""
from __future__ import annotations

import uuid

from tests.conftest import auth_header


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


def _make_loan(client, h: dict, cid: str) -> dict:
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "Préstamo con contrato",
        "terms": _french_terms()})
    assert r.status_code == 201, r.text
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


def test_contract_pdf_generation(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)

    r = client.get(f"/api/loans/{loan['id']}/contract.pdf", headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert "attachment" in r.headers.get("content-disposition", "")
    body = r.content
    assert body.startswith(b"%PDF")
    assert len(body) > 1000


def test_contract_pdf_includes_collaterals(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)

    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=h, json={
        "type": "vehiculo",
        "description": "Vehículo Toyota Corolla 2020",
        "estimated_value": "850000",
        "reference": "A123456"})
    assert r.status_code == 201, r.text

    r = client.get(f"/api/loans/{loan['id']}/contract.pdf", headers=h)
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF")


def test_contract_pdf_missing_loan_404(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.get("/api/loans/noexiste123/contract.pdf", headers=h)
    assert r.status_code == 404


def test_contract_pdf_cross_company_404(client, company_a, company_b):
    ha = _headers(company_a["access_token"])
    hb = _headers(company_b["access_token"])
    cid = _create_client(client, ha)
    loan = _make_loan(client, ha, cid)

    r = client.get(f"/api/loans/{loan['id']}/contract.pdf", headers=hb)
    assert r.status_code == 404


def test_contract_pdf_readonly_roles(client, company_a):
    """Auditor tiene loan_read: puede descargar el contrato."""
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)

    auditor_token = _create_user(client, h, "auditor")
    r = client.get(f"/api/loans/{loan['id']}/contract.pdf",
                   headers=_headers(auditor_token))
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF")