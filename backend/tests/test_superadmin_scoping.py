"""Regresión post-v1.0.0: el superadmin global (company_id NULL) debe recibir
400 "Esta operación requiere una empresa asignada" — nunca 500 — en las
operaciones de ámbito empresa que insertan filas con company_id NOT NULL.

Clase de bug: superadmin tiene company_id=None; los endpoints que insertaban
con `company_id=user.company_id` lanzaban NotNullViolation → 500. El guard
`deps.ensure_company(user)` los convierte en 400 controlado.

Los flujos que primero hacen lookup company-scoped (POST /api/loans,
POST /api/collections/cases, colaterales) ya devolvían 404 limpio; se fijan
aquí como comportamiento esperado (no 500).
"""
from __future__ import annotations

import uuid

from tests.conftest import auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --- Contabilidad: GET/POST /accounts, POST /entries, GET /trial-balance ---

def test_superadmin_list_accounts_requires_company(client, superadmin_token):
    r = client.get("/api/accounting/accounts",
                   headers=_headers(superadmin_token))
    assert r.status_code == 400, r.text
    assert "empresa" in r.json()["detail"].lower()


def test_superadmin_create_account_requires_company(client, superadmin_token):
    r = client.post("/api/accounting/accounts", headers=_headers(superadmin_token),
                    json={"code": "1101", "name": "Caja General", "type": "asset"})
    assert r.status_code == 400, r.text
    assert "empresa" in r.json()["detail"].lower()


def test_superadmin_post_manual_entry_requires_company(client, superadmin_token):
    r = client.post("/api/accounting/entries", headers=_headers(superadmin_token),
                    json={
                        "entry_date": "2026-01-15",
                        "description": "Asiento de prueba superadmin",
                        "lines": [
                            {"account_code": "1101", "debit": "100", "credit": "0"},
                            {"account_code": "4100", "debit": "0", "credit": "100"},
                        ],
                    })
    assert r.status_code == 400, r.text
    assert "empresa" in r.json()["detail"].lower()


def test_superadmin_trial_balance_requires_company(client, superadmin_token):
    r = client.get("/api/accounting/trial-balance",
                   headers=_headers(superadmin_token))
    assert r.status_code == 400, r.text
    assert "empresa" in r.json()["detail"].lower()


# --- Clientes e inversiones ---

def test_superadmin_create_client_requires_company(client, superadmin_token):
    r = client.post("/api/clients", headers=_headers(superadmin_token),
                    json={"document_type": "cedula",
                          "document_number": f"{uuid.uuid4().int % 10**11:011d}",
                          "first_name": "Ana", "last_name": "Gómez"})
    assert r.status_code == 400, r.text
    assert "empresa" in r.json()["detail"].lower()


def test_superadmin_create_investment_requires_company(client, superadmin_token):
    r = client.post("/api/investments", headers=_headers(superadmin_token),
                    json={"amount": "5000", "investor_name": "Inversionista X",
                          "date": "2026-01-15"})
    assert r.status_code == 400, r.text
    assert "empresa" in r.json()["detail"].lower()


# --- Flujos con lookup company-scoped previo: 404 limpio, nunca 500 ---

def test_superadmin_create_loan_is_clean_404(client, superadmin_token):
    r = client.post("/api/loans", headers=_headers(superadmin_token),
                    json={"client_id": uuid.uuid4().hex,
                          "product_name": "Préstamo test",
                          "terms": {"principal": "10000",
                                    "annual_rate_pct": "12",
                                    "interest_type": "outstanding",
                                    "rate_basis": "annual",
                                    "periodicity": "monthly",
                                    "method": "french",
                                    "installments": 6,
                                    "start_date": "2026-01-01"}})
    assert r.status_code == 404, r.text


def test_superadmin_create_collection_case_is_clean_404(client, superadmin_token):
    r = client.post("/api/collections/cases", headers=_headers(superadmin_token),
                    json={"loan_id": uuid.uuid4().hex,
                          "priority": "normal", "notes": "test"})
    assert r.status_code == 404, r.text


# --- Control positivo: el guard no rompe el flujo normal de una empresa ---

def test_company_admin_flow_still_works(client, company_a):
    h = _headers(company_a["access_token"])
    # Cliente → 201
    r = client.post("/api/clients", headers=h,
                    json={"document_type": "cedula",
                          "document_number": f"{uuid.uuid4().int % 10**11:011d}",
                          "first_name": "Bea", "last_name": "Lugo"})
    assert r.status_code == 201, r.text
    # Plan contable sembrado → 200 con cuentas
    r = client.get("/api/accounting/accounts", headers=h)
    assert r.status_code == 200, r.text
    assert len(r.json()) > 0
    # Inversión → 201
    r = client.post("/api/investments", headers=h,
                    json={"amount": "1000", "investor_name": "Ana",
                          "date": "2026-02-01"})
    assert r.status_code == 201, r.text