"""Tests de aislamiento multiempresa y RBAC."""
from tests.conftest import _unique_email, auth_header


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_user_list_is_company_scoped(client, company_a, company_b):
    # A lista solo sus usuarios.
    r = client.get("/api/users", headers=_headers(company_a["access_token"]))
    assert r.status_code == 200
    users_a = r.json()
    assert len(users_a) == 1
    assert users_a[0]["email"] == company_a["email"]
    assert users_a[0]["company_id"] == company_a["company_id"]

    # B ve solo los suyos.
    r = client.get("/api/users", headers=_headers(company_b["access_token"]))
    users_b = r.json()
    assert len(users_b) == 1
    assert users_b[0]["email"] == company_b["email"]
    assert {u["email"] for u in users_a}.isdisjoint({u["email"] for u in users_b})


def test_cannot_patch_user_of_other_company(client, company_a, company_b):
    # El admin de A intenta desactivar un usuario inexistente en su empresa
    # (id del admin de B) → 404, no 403 ni éxito: el recurso es invisible.
    r = client.get("/api/users", headers=_headers(company_b["access_token"]))
    b_admin_id = r.json()[0]["id"]
    r = client.patch(f"/api/users/{b_admin_id}?active=false",
                     headers=_headers(company_a["access_token"]))
    assert r.status_code == 404


def test_rbac_cashier_cannot_manage_users(client, company_a):
    h = _headers(company_a["access_token"])
    caja_email = "caja-rbac@example.com"
    r = client.post("/api/users", headers=h, json={
        "email": caja_email, "password": "Cajera123!", "full_name": "Cajera",
        "role": "cashier"})
    assert r.status_code == 201, r.text
    # Login del cajero y verificación de permisos.
    r = client.post("/api/auth/login",
                    json={"email": caja_email, "password": "Cajera123!"})
    assert r.status_code == 200
    cashier_token = r.json()["access_token"]
    assert r.json()["user"]["role"] == "cashier"
    # El cajero NO tiene user:manage → 403 al listar/crear usuarios.
    assert client.get("/api/users", headers=_headers(cashier_token)).status_code == 403
    assert client.post("/api/users", headers=_headers(cashier_token), json={
        "email": "otro@example.com", "password": "Clave12345!",
        "full_name": "Otro", "role": "manager"}).status_code == 403


def test_cannot_create_user_with_superadmin_role(client, company_a):
    r = client.post("/api/users", headers=_headers(company_a["access_token"]), json={
        "email": "fake-super@example.com", "password": "Clave12345!",
        "full_name": "Intento", "role": "superadmin"})
    assert r.status_code == 422  # validation error: rol no permitido


def test_cannot_demote_last_company_admin(client, company_a):
    h = _headers(company_a["access_token"])
    # Creamos un segundo admin y luego intentamos degradar al último activo.
    r = client.post("/api/users", headers=h, json={
        "email": "admin2-a@example.com", "password": "Clave12345!",
        "full_name": "Admin Dos", "role": "company_admin"})
    assert r.status_code == 201, r.text
    second_id = r.json()["id"]
    # Degradar el segundo admin a manager queda permitido (queda el original).
    r = client.patch(f"/api/users/{second_id}?role=manager", headers=h)
    assert r.status_code == 200
    # Degradar el único admin restante → 400.
    r = client.patch(f"/api/users/{second_id}?role=manager", headers=h)
    assert r.status_code == 200
    admin_id = next(u["id"] for u in
                    client.get("/api/users", headers=h).json()
                    if u["email"] == company_a["email"])
    r = client.patch(f"/api/users/{admin_id}?role=manager", headers=h)
    assert r.status_code == 400


def test_superadmin_panel_requires_superadmin(client, company_a, superadmin_token):
    h_company = _headers(company_a["access_token"])
    h_super = _headers(superadmin_token)
    # Admin de empresa: 403.
    assert client.get("/api/superadmin/companies", headers=h_company).status_code == 403
    assert client.post("/api/superadmin/companies", headers=h_company, json={
        "name": "X", "admin_email": "x@example.com", "admin_password": "Clave12345!",
        "admin_full_name": "X"}).status_code == 403
    # Superadmin: 200 y puede crear empresas.
    r = client.get("/api/superadmin/companies", headers=h_super)
    assert r.status_code == 200
    assert len(r.json()) >= 2  # A y B (y quizá otras de tests previos)
    r = client.post("/api/superadmin/companies", headers=h_super, json={
        "name": "Empresa C SA", "rnc": "1-99-000000-0", "currency": "DOP",
        "admin_email": "admin-c@example.com", "admin_password": "Clave12345!",
        "admin_full_name": "Admin C"})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "Empresa C SA"


def test_inactive_user_cannot_authenticate(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.post("/api/users", headers=h, json={
        "email": "temp-a@example.com", "password": "Clave12345!",
        "full_name": "Temporal", "role": "cashier"})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    # Login funciona mientras está activo.
    assert client.post("/api/auth/login",
                      json={"email": "temp-a@example.com",
                            "password": "Clave12345!"}).status_code == 200
    # Desactivarlo → 403 al intentar login.
    assert client.patch(f"/api/users/{uid}?active=false", headers=h).status_code == 200
    assert client.post("/api/auth/login",
                      json={"email": "temp-a@example.com",
                            "password": "Clave12345!"}).status_code == 403