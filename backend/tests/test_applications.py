"""Fase 8: solicitudes digitales — flujo público, decisión del staff, RBAC."""
from __future__ import annotations

from tests.conftest import _unique_email, auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _public_payload(**overrides) -> dict:
    base = {
        "document_type": "cedula",
        "document_number": "001-1234567-8",
        "first_name": "María",
        "last_name": "Pérez",
        "phone": "809-555-0100",
        "email": "solicitante@example.com",
        "product_name": "Préstamo Personal",
        "amount": "100000",
        "interest_type": "outstanding",
        "rate_pct": "12",
        "rate_basis": "annual",
        "periodicity": "monthly",
        "installments": 12,
        "method": "french",
    }
    base.update(overrides)
    return base


def _public_token(client, h: dict) -> str:
    r = client.get("/api/applications/public-link", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _submit(client, token: str, payload: dict):
    return client.post(f"/api/public/applications/{token}", json=payload)


def _create_user(client, h: dict, role: str) -> str:
    """Crea un usuario con rol dado y devuelve su access token."""
    email = _unique_email(role, None)
    r = client.post("/api/users", headers=h, json={
        "email": email, "password": "Secreta123!", "full_name": f"U {role}",
        "role": role})
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login",
                        json={"email": email, "password": "Secreta123!"})
    assert login.status_code == 200, login.text
    return login.json()["access_token"]


# --- Enlace público ------------------------------------------------------


def test_public_link_only_company_admin(client, company_a, company_b):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    assert len(token) == 32
    # manager NO tiene company_manage → 403.
    mgr = _create_user(client, ha, "manager")
    r = client.get("/api/applications/public-link", headers=_headers(mgr))
    assert r.status_code == 403


def test_public_submit_creates_pending(client, company_a):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    r = _submit(client, token, _public_payload())
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["status"] == "pending"
    assert data["currency"] == "DOP"  # fijada desde Company, no del cliente
    assert data["amount"] == "100000"
    assert data["rate_pct"] == "12"
    assert data["full_name"] == "María Pérez"
    assert data["loan_id"] is None
    assert data["client_id"] is None


def test_public_submit_ignores_client_currency(client, company_a):
    """El formulario público NO acepta moneda: se fija desde Company."""
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    payload = _public_payload()
    payload["currency"] = "XXX"  # campo inexistente en el esquema
    r = _submit(client, token, payload)
    assert r.status_code == 201, r.text
    assert r.json()["currency"] == "DOP"


def test_public_submit_company_b_currency_usd(client, company_b):
    hb = auth_header(company_b["access_token"])
    token = _public_token(client, hb)
    r = _submit(client, token, _public_payload())
    assert r.status_code == 201, r.text
    assert r.json()["currency"] == "USD"


def test_public_submit_invalid_token_404(client):
    r = _submit(client, "token-inexistente-0000000000000000",
                 _public_payload())
    assert r.status_code == 404


def test_public_submit_validation_errors(client, company_a):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    # cédula sin nombres → 422
    bad = _public_payload(first_name=None, last_name=None)
    assert _submit(client, token, bad).status_code == 422
    # RNC sin razón social → 422
    bad = _public_payload(document_type="rnc", first_name=None,
                           last_name=None, name=None)
    assert _submit(client, token, bad).status_code == 422
    # monto inválido → 422
    assert _submit(client, token, _public_payload(amount="abc")).status_code == 422
    assert _submit(client, token, _public_payload(amount="-5")).status_code == 422
    # installments < 1 → 422
    assert _submit(client, token,
                   _public_payload(installments=0)).status_code == 422


def test_public_submit_rnc_ok(client, company_a):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    payload = _public_payload(document_type="rnc", document_number="1-30-111111-1",
                               first_name=None, last_name=None,
                               name="Comercial Duarte SRL")
    r = _submit(client, token, payload)
    assert r.status_code == 201, r.text
    assert r.json()["full_name"] == "Comercial Duarte SRL"


# --- Listado y aislamiento ------------------------------------------------


def test_list_and_status_filter(client, company_a, company_b):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    _submit(client, token, _public_payload(document_number="001-1111111-1"))
    _submit(client, token, _public_payload(document_number="001-2222222-2"))
    r = client.get("/api/applications", headers=ha)
    assert r.status_code == 200, r.text
    assert len(r.json()) == 2
    r = client.get("/api/applications?status=pending", headers=ha)
    assert r.status_code == 200
    assert len(r.json()) == 2
    r = client.get("/api/applications?status=approved", headers=ha)
    assert r.status_code == 200
    assert r.json() == []
    # Empresa B no ve las solicitudes de A.
    hb = auth_header(company_b["access_token"])
    r = client.get("/api/applications", headers=hb)
    assert r.status_code == 200
    assert r.json() == []


def test_cross_company_get_404(client, company_a, company_b):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    app_id = _submit(client, token, _public_payload()).json()["id"]
    hb = auth_header(company_b["access_token"])
    r = client.get(f"/api/applications/{app_id}", headers=hb)
    assert r.status_code == 404


# --- Decisión: aprobación --------------------------------------------------


def test_approve_creates_client_and_pending_loan(client, company_a):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    app_id = _submit(client, token, _public_payload()).json()["id"]
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={"notes": "Aprobado tras verificación"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "approved"
    assert data["loan_id"] is not None
    assert data["client_id"] is not None
    assert data["decided_by"] is not None
    assert data["decision_notes"] == "Aprobado tras verificación"

    # El préstamo nace pending con snapshot desde lo solicitado.
    r = client.get(f"/api/loans/{data['loan_id']}", headers=ha)
    assert r.status_code == 200, r.text
    loan = r.json()
    assert loan["status"] == "pending"
    terms = loan["terms"]
    assert terms["principal"] == "100000.00"
    # El motor normaliza la tasa a 6 decimales (Decimal cuantizado).
    assert terms["annual_rate_pct"] == "12.000000"
    assert terms["interest_type"] == "outstanding"
    assert terms["method"] == "french"
    assert terms["installments"] == 12

    # El cliente quedó registrado con su documento.
    r = client.get("/api/clients?q=001-1234567-8", headers=ha)
    assert r.status_code == 200
    clients = r.json()
    assert len(clients) == 1
    assert clients[0]["id"] == data["client_id"]


def test_approve_reuses_existing_client(client, company_a):
    ha = auth_header(company_a["access_token"])
    # Cliente existente con el mismo documento.
    r = client.post("/api/clients", headers=ha, json={
        "document_type": "cedula", "document_number": "001-9999999-9",
        "first_name": "Reutilizado", "last_name": "Cliente"})
    assert r.status_code == 201, r.text
    existing_client_id = r.json()["id"]

    token = _public_token(client, ha)
    app_id = _submit(client, token, _public_payload(
        document_number="001-9999999-9")).json()["id"]
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={})
    assert r.status_code == 200, r.text
    assert r.json()["client_id"] == existing_client_id
    # No se duplicó el cliente.
    r = client.get("/api/clients?q=001-9999999-9", headers=ha)
    assert len(r.json()) == 1


def test_double_decision_409(client, company_a):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    app_id = _submit(client, token, _public_payload()).json()["id"]
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={})
    assert r.status_code == 200
    # Re-aprobar o rechazar una solicitud decidida → 409.
    assert client.post(f"/api/applications/{app_id}/approve", headers=ha,
                       json={}).status_code == 409
    assert client.post(f"/api/applications/{app_id}/reject", headers=ha,
                       json={}).status_code == 409


def test_reject_flow(client, company_a):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    app_id = _submit(client, token, _public_payload()).json()["id"]
    r = client.post(f"/api/applications/{app_id}/reject", headers=ha,
                    json={"notes": "Documento ilegible"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "rejected"
    assert data["loan_id"] is None
    assert data["client_id"] is None
    assert data["decision_notes"] == "Documento ilegible"
    # El listado filtrado por rechazadas la incluye.
    r = client.get("/api/applications?status=rejected", headers=ha)
    assert len(r.json()) == 1


# --- RBAC -----------------------------------------------------------------


def test_credit_officer_reads_but_cannot_approve(client, company_a):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    app_id = _submit(client, token, _public_payload()).json()["id"]
    officer = _create_user(client, ha, "credit_officer")
    ho = _headers(officer)
    # loan_read: puede ver.
    assert client.get("/api/applications", headers=ho).status_code == 200
    assert client.get(f"/api/applications/{app_id}",
                      headers=ho).status_code == 200
    # loan_approve: NO tiene → 403 en ambas decisiones.
    assert client.post(f"/api/applications/{app_id}/approve", headers=ho,
                       json={}).status_code == 403
    assert client.post(f"/api/applications/{app_id}/reject", headers=ho,
                       json={}).status_code == 403


def test_cashier_can_read_applications(client, company_a):
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    _submit(client, token, _public_payload())
    cashier = _create_user(client, ha, "cashier")
    r = client.get("/api/applications", headers=_headers(cashier))
    assert r.status_code == 200
    assert len(r.json()) == 1