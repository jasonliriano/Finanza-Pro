"""Fase 4: CRUD de clientes, identidad RD, búsqueda y bloqueo."""
from __future__ import annotations


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_client_crud_flow(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.post("/api/clients", headers=h, json={
        "document_type": "cedula", "document_number": "001-1234567-8",
        "first_name": "Juan", "last_name": "Pérez",
        "phone": "809-555-0100",
    })
    assert r.status_code == 201
    cid = r.json()["id"]
    assert r.json()["full_name"] == "Juan Pérez"
    assert r.json()["active"] is True

    # PATCH actualiza.
    r = client.patch(f"/api/clients/{cid}", headers=h,
                     json={"phone": "809-555-9999"})
    assert r.status_code == 200
    assert r.json()["phone"] == "809-555-9999"

    # Listado y detalle.
    r = client.get("/api/clients", headers=h)
    assert r.status_code == 200
    assert any(c["id"] == cid for c in r.json())

    # Bloqueo (soft delete) — el cliente queda inactivo.
    r = client.delete(f"/api/clients/{cid}", headers=h)
    assert r.status_code == 200
    assert r.json()["active"] is False


def test_client_duplicate_document_rejected(client, company_a):
    h = _headers(company_a["access_token"])
    body = {"document_type": "cedula", "document_number": "001-9999999-1",
            "first_name": "Ana", "last_name": "Gómez"}
    assert client.post("/api/clients", headers=h, json=body).status_code == 201
    r = client.post("/api/clients", headers=h, json=body)
    assert r.status_code == 409


def test_client_search_by_name_and_document(client, company_a):
    h = _headers(company_a["access_token"])
    client.post("/api/clients", headers=h, json={
        "document_type": "cedula", "document_number": "402-0000001-0",
        "first_name": "Carmen", "last_name": "Ramírez"})
    client.post("/api/clients", headers=h, json={
        "document_type": "cedula", "document_number": "402-0000002-0",
        "first_name": "Luis", "last_name": "Almonte"})
    r = client.get("/api/clients?q=carmen", headers=h)
    assert r.status_code == 200
    assert all("Carmen" in c["full_name"] for c in r.json())
    assert len(r.json()) >= 1


def test_client_isolated_between_companies(client, company_a, company_b):
    ha, hb = _headers(company_a["access_token"]), _headers(company_b["access_token"])
    r = client.post("/api/clients", headers=ha, json={
        "document_type": "cedula", "document_number": "001-7777777-7",
        "first_name": "Solo", "last_name": "EmpresaA"})
    assert r.status_code == 201
    cid = r.json()["id"]
    # B no ve el cliente de A.
    r = client.get(f"/api/clients/{cid}", headers=hb)
    assert r.status_code == 404


def test_client_rnc_flow(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.post("/api/clients", headers=h, json={
        "document_type": "rnc", "document_number": "1-30-00000-1",
        "name": "Comercialora SRL", "phone": "809-555-2222"})
    assert r.status_code == 201
    assert r.json()["document_type"] == "rnc"