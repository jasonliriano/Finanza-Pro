"""Tests de autenticación: registro, login, lockout, refresh, 2FA, cambio de contraseña."""
from app.security import totp_code
from tests.conftest import _unique_email


def _login(client, email, password):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_register_company_returns_tokens_and_login_works(client, company_a):
    assert company_a["access_token"]
    assert company_a["refresh_token"]
    r = _login(client, company_a["email"], "Secreta123!")
    assert r.status_code == 200
    body = r.json()
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["requires_2fa"] is False
    assert body["user"]["role"] == "company_admin"
    assert body["user"]["company_id"]


def test_register_duplicate_email_conflict(client, company_a):
    r = client.post("/api/auth/register-company", json={
        "name": "Otra SRL", "currency": "DOP",
        "admin_email": company_a["email"], "admin_password": "Secreta123!",
        "admin_full_name": "Intento"})
    assert r.status_code == 409


def test_login_wrong_password_unauthorized(client, company_a):
    r = _login(client, company_a["email"], "mala-password")
    assert r.status_code == 401


def test_login_lockout_after_max_failures(client, company_a, request):
    # Creamos un usuario cajero dedicado para no bloquear al admin de la fixture.
    caja_email = _unique_email("caja", request)
    r = client.post("/api/users",
                    headers={"Authorization": f"Bearer {company_a['access_token']}"},
                    json={"email": caja_email, "password": "Cajera123!",
                          "full_name": "Cajera Uno", "role": "cashier"})
    assert r.status_code == 201, r.text
    for _ in range(5):
        assert _login(client, caja_email, "incorrecta").status_code == 401
    # Sexto intento (aunque sea con contraseña correcta): cuenta bloqueada.
    r = _login(client, caja_email, "Cajera123!")
    assert r.status_code == 423


def test_me_endpoint(client, company_a):
    r = client.get("/api/auth/me",
                   headers={"Authorization": f"Bearer {company_a['access_token']}"})
    assert r.status_code == 200
    assert r.json()["email"] == company_a["email"]


def test_unauthenticated_and_invalid_token(client):
    assert client.get("/api/users").status_code == 401
    assert client.get("/api/users",
                      headers={"Authorization": "Bearer no-es-un-jwt"}).status_code == 401


def test_refresh_rotation_revokes_old_token(client, company_a):
    old_refresh = company_a["refresh_token"]
    r = client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert r.status_code == 200
    pair = r.json()
    assert pair["access_token"] and pair["refresh_token"] != old_refresh
    # El refresh antiguo quedó revocado por la rotación.
    r2 = client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert r2.status_code == 401


def test_logout_revokes_refresh_token(client, company_a):
    h = {"Authorization": f"Bearer {company_a['access_token']}"}
    r = client.post("/api/auth/logout",
                    json={"refresh_token": company_a["refresh_token"]}, headers=h)
    assert r.status_code == 204
    r2 = client.post("/api/auth/refresh",
                     json={"refresh_token": company_a["refresh_token"]})
    assert r2.status_code == 401


def test_change_password_revokes_refresh_and_allows_new_login(client, company_a):
    h = {"Authorization": f"Bearer {company_a['access_token']}"}
    r = client.post("/api/auth/change-password",
                    json={"current_password": "Secreta123!", "new_password": "NuevaSegura1!"},
                    headers=h)
    assert r.status_code == 204
    # Refresh antiguo inválido tras el cambio.
    assert client.post("/api/auth/refresh",
                       json={"refresh_token": company_a["refresh_token"]}).status_code == 401
    # Login con contraseña actualizada funciona y emite tokens nuevos.
    r2 = _login(client, company_a["email"], "NuevaSegura1!")
    assert r2.status_code == 200
    assert r2.json()["access_token"]
    # La contraseña vieja ya no sirve.
    assert _login(client, company_a["email"], "Secreta123!").status_code == 401


def test_change_password_wrong_current_unauthorized(client, company_a):
    h = {"Authorization": f"Bearer {company_a['access_token']}"}
    r = client.post("/api/auth/change-password",
                    json={"current_password": "mala", "new_password": "NuevaSegura1!"},
                    headers=h)
    assert r.status_code == 401


def test_two_factor_full_flow(client, company_a):
    h = {"Authorization": f"Bearer {company_a['access_token']}"}

    # Paso 1 con contraseña incorrecta: 401.
    r = client.post("/api/auth/2fa/enable/start",
                    json={"password": "mala"}, headers=h)
    assert r.status_code == 401

    # Paso 1 correcto: obtiene secreto TOTP.
    r = client.post("/api/auth/2fa/enable/start",
                    json={"password": "Secreta123!"}, headers=h)
    assert r.status_code == 200
    secret = r.json()["secret"]
    assert r.json()["provisioning_uri"].startswith("otpauth://totp/")

    # Confirmación con código inválido: 401.
    r = client.post("/api/auth/2fa/enable/confirm",
                    json={"password": "Secreta123!", "totp_code": "000000"}, headers=h)
    assert r.status_code == 401

    # Confirmación con código válido: activa 2FA.
    code = totp_code(secret)
    r = client.post("/api/auth/2fa/enable/confirm",
                    json={"password": "Secreta123!", "totp_code": code}, headers=h)
    assert r.status_code == 204

    # Login ahora exige 2FA: access_token vacío y requires_2fa=True.
    r = _login(client, company_a["email"], "Secreta123!")
    assert r.status_code == 200
    body = r.json()
    assert body["requires_2fa"] is True
    assert body["access_token"] == ""

    # 2FA/login con código inválido: 401.
    r = client.post("/api/auth/2fa/login",
                    json={"email": company_a["email"], "password": "Secreta123!",
                          "totp_code": "000000"})
    assert r.status_code == 401

    # 2FA/login correcto: emite tokens utilizables.
    r = client.post("/api/auth/2fa/login",
                    json={"email": company_a["email"], "password": "Secreta123!",
                          "totp_code": totp_code(secret)})
    assert r.status_code == 200
    token = r.json()["access_token"]
    assert token
    r2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r2.status_code == 200
