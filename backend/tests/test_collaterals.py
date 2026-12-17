"""Fase 9: garantías — CRUD ligado a préstamos, ciclo de vida y aislamiento."""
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
        "client_id": cid, "product_name": "Préstamo con garantía",
        "terms": _french_terms()})
    assert r.status_code == 201, r.text
    return r.json()


def _create_user(client, h: dict, role: str) -> str:
    # Email único por llamada (uuid): la BD persiste toda la sesión de tests.
    email = f"{role}-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/users", headers=h, json={
        "email": email, "password": "Secreta123!", "full_name": f"U {role}",
        "role": role})
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login",
                        json={"email": email, "password": "Secreta123!"})
    assert login.status_code == 200, login.text
    return login.json()["access_token"]


def _collateral_payload(**overrides) -> dict:
    base = {
        "type": "vehiculo",
        "description": "Vehículo Toyota Corolla 2020, placa A123456",
        "estimated_value": "850000",
        "reference": "A123456",
    }
    base.update(overrides)
    return base


# --- CRUD básico ----------------------------------------------------------


def test_create_and_list_collaterals(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)

    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=h,
                    json=_collateral_payload())
    assert r.status_code == 201, r.text
    col = r.json()
    assert col["type"] == "vehiculo"
    assert col["status"] == "active"
    assert col["estimated_value"] == "850000.00"
    assert col["currency"] == "DOP"
    assert col["loan_id"] == loan["id"]
    assert col["released_at"] is None

    r = client.get(f"/api/loans/{loan['id']}/collaterals", headers=h)
    assert r.status_code == 200
    assert len(r.json()) == 1

    r = client.get(f"/api/collaterals/{col['id']}", headers=h)
    assert r.status_code == 200
    assert r.json()["id"] == col["id"]


def test_create_collateral_requires_valid_type(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)

    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=h,
                    json=_collateral_payload(type="invalido"))
    assert r.status_code == 422

    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=h,
                    json=_collateral_payload(type="inmueble",
                                             description="Finca rústica"))
    assert r.status_code == 201, r.text


def test_collateral_on_missing_loan_404(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.post("/api/loans/noexiste123/collaterals", headers=h,
                    json=_collateral_payload())
    assert r.status_code == 404


def test_update_collateral(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=h,
                    json=_collateral_payload())
    col_id = r.json()["id"]

    r = client.patch(f"/api/collaterals/{col_id}", headers=h, json={
        "estimated_value": "900000", "notes": "Reavalúo ajustado"})
    assert r.status_code == 200, r.text
    assert r.json()["estimated_value"] == "900000.00"
    assert r.json()["notes"] == "Reavalúo ajustado"


# --- Ciclo de vida ------------------------------------------------------------


def test_release_collateral(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=h,
                    json=_collateral_payload())
    col_id = r.json()["id"]

    r = client.post(f"/api/collaterals/{col_id}/release", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "released"
    assert r.json()["released_at"] is not None
    assert r.json()["released_by"]

    # Ya liberada: 409 al liberar/editar/eliminar de nuevo.
    assert client.post(f"/api/collaterals/{col_id}/release",
                       headers=h).status_code == 409
    assert client.patch(f"/api/collaterals/{col_id}", headers=h,
                        json={"notes": "x"}).status_code == 409
    assert client.delete(f"/api/collaterals/{col_id}",
                         headers=h).status_code == 409


def test_execute_collateral(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=h,
                    json=_collateral_payload())
    col_id = r.json()["id"]

    r = client.post(f"/api/collaterals/{col_id}/execute", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "executed"

    assert client.post(f"/api/collaterals/{col_id}/execute",
                       headers=h).status_code == 409
    assert client.post(f"/api/collaterals/{col_id}/release",
                       headers=h).status_code == 409


def test_delete_active_collateral(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=h,
                    json=_collateral_payload())
    col_id = r.json()["id"]

    r = client.delete(f"/api/collaterals/{col_id}", headers=h)
    assert r.status_code == 204

    # Fase 23: borrado lógico — la garantía desaparece de las listas y
    # deja de ser accesible, pero la fila se conserva (trazabilidad).
    r = client.get(f"/api/loans/{loan['id']}/collaterals", headers=h)
    assert r.json() == []
    assert client.get(f"/api/collaterals/{col_id}",
                      headers=h).status_code == 404
    assert client.delete(f"/api/collaterals/{col_id}",
                         headers=h).status_code == 404


# --- RBAC y aislamiento ------------------------------------------------------


def test_collateral_rbac_cashier_cannot_write(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)

    cashier_token = _create_user(client, h, "cashier")
    ch = _headers(cashier_token)

    # cashier tiene loan_read: puede listar, no puede crear.
    assert client.get(f"/api/loans/{loan['id']}/collaterals",
                      headers=ch).status_code == 200
    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=ch,
                    json=_collateral_payload())
    assert r.status_code == 403


def test_collateral_cross_company_404(client, company_a, company_b):
    ha = _headers(company_a["access_token"])
    hb = _headers(company_b["access_token"])
    cid = _create_client(client, ha)
    loan = _make_loan(client, ha, cid)
    r = client.post(f"/api/loans/{loan['id']}/collaterals", headers=ha,
                    json=_collateral_payload())
    col_id = r.json()["id"]

    # Empresa B no ve ni toca la garantía de la empresa A.
    assert client.get(f"/api/collaterals/{col_id}",
                      headers=hb).status_code == 404
    assert client.patch(f"/api/collaterals/{col_id}", headers=hb,
                        json={"notes": "x"}).status_code == 404
    assert client.delete(f"/api/collaterals/{col_id}",
                         headers=hb).status_code == 404
    assert client.post(f"/api/loans/{loan['id']}/collaterals",
                       headers=hb, json=_collateral_payload()).status_code == 404