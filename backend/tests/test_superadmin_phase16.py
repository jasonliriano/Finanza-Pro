"""Fase 16: hardening del superadmin — ciclo de vida de empresas, visión
global de usuarios, métricas de plataforma y bloqueo inmediato de tenants
suspendidos/cerrados.

Decisiones verificadas aquí:
- La suspensión se aplica en CADA request autenticado (deps._assert_company_active),
  no solo en login: un JWT vigente de empresa suspendida devuelve 403 al instante.
- El bloqueo también cubre login, 2FA/login, refresh y el enlace público de
  solicitudes (404 uniforme, sin filtrar existencia).
- La reactivación (suspended→active) restaura el acceso sin emitirsión nueva.
- closed es definitivo pero el mecanismo es el mismo (403/404).
- Los superadmin globales (company_id NULL) nunca se bloquean por su empresa.
- El resto de empresas no se ve afectado por la suspensión de una (aislamiento).
"""
from __future__ import annotations

from tests.conftest import _unique_email, auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _set_status(client, headers: dict, company_id: str, new_status: str):
    return client.patch(f"/api/superadmin/companies/{company_id}/status",
                        headers=headers,
                        json={"status": new_status})


def _public_payload() -> dict:
    return {
        "document_type": "cedula",
        "document_number": "001-7654321-9",
        "first_name": "Ana",
        "last_name": "Gómez",
        "phone": "809-555-0200",
        "email": "solicitante-16@example.com",
        "product_name": "Préstamo Fase 16",
        "amount": "50000",
        "interest_type": "outstanding",
        "rate_pct": "12",
        "rate_basis": "annual",
        "periodicity": "monthly",
        "installments": 6,
        "method": "french",
    }


# ---------------------------------------------------------------------------
# Bloqueo inmediato de empresas suspendidas/cerradas
# ---------------------------------------------------------------------------


def test_suspension_blocks_authenticated_access_immediately(
        client, company_a, company_b, superadmin_token):
    """Un JWT vigente deja de funcionar al instante tras suspender la empresa."""
    hs = _headers(superadmin_token)
    ha = _headers(company_a["access_token"])

    # Before: acceso normal.
    assert client.get("/api/auth/me", headers=ha).status_code == 200

    r = _set_status(client, hs, company_a["company_id"], "suspended")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "suspended"

    # After: el mismo token devuelve 403 en cualquier ruta autenticada.
    assert client.get("/api/auth/me", headers=ha).status_code == 403
    assert client.get("/api/clients", headers=ha).status_code == 403
    # Login con credenciales válidas también se bloquea.
    r = client.post("/api/auth/login", json={
        "email": company_a["email"], "password": company_a["password"]})
    assert r.status_code == 403
    # Y el refresh no emite tokens nuevos.
    r = client.post("/api/auth/refresh",
                    json={"refresh_token": company_a["refresh_token"]})
    assert r.status_code == 403

    # Otras empresas NO se ven afectadas (aislamiento multiempresa).
    hb = _headers(company_b["access_token"])
    assert client.get("/api/auth/me", headers=hb).status_code == 200


def test_reactivation_restores_access(client, company_a, superadmin_token):
    """suspended → active restaura el acceso con los mismos tokens."""
    hs = _headers(superadmin_token)
    ha = _headers(company_a["access_token"])

    assert _set_status(client, hs, company_a["company_id"],
                       "suspended").status_code == 200
    assert client.get("/api/auth/me", headers=ha).status_code == 403

    assert _set_status(client, hs, company_a["company_id"],
                       "active").status_code == 200
    assert client.get("/api/auth/me", headers=ha).status_code == 200
    r = client.post("/api/auth/login", json={
        "email": company_a["email"], "password": company_a["password"]})
    assert r.status_code == 200


def test_closed_company_blocks_access(client, company_a, superadmin_token):
    """closed aplica el mismo bloqueo que suspended."""
    hs = _headers(superadmin_token)
    ha = _headers(company_a["access_token"])

    assert _set_status(client, hs, company_a["company_id"],
                       "closed").status_code == 200
    assert client.get("/api/auth/me", headers=ha).status_code == 403
    r = client.post("/api/auth/login", json={
        "email": company_a["email"], "password": company_a["password"]})
    assert r.status_code == 403


def test_suspension_blocks_public_application_link(client, company_a,
                                                     superadmin_token):
    """El enlace público de solicitudes devuelve 404 uniforme si la empresa
    no está activa (no se filtra si el token existe)."""
    hs = _headers(superadmin_token)
    ha = _headers(company_a["access_token"])

    r = client.get("/api/applications/public-link", headers=ha)
    assert r.status_code == 200, r.text
    token = r.json()["token"]

    # Activa: la solicitud pública se acepta.
    r = client.post(f"/api/public/applications/{token}", json=_public_payload())
    assert r.status_code == 201, r.text

    # Suspendida: 404 uniforme.
    assert _set_status(client, hs, company_a["company_id"],
                       "suspended").status_code == 200
    r = client.post(f"/api/public/applications/{token}", json=_public_payload())
    assert r.status_code == 404

    # Reactivada: vuelve a aceptar.
    assert _set_status(client, hs, company_a["company_id"],
                       "active").status_code == 200
    r = client.post(f"/api/public/applications/{token}", json=_public_payload())
    assert r.status_code == 201, r.text


def test_superadmin_is_never_blocked_by_its_own_actions(client, company_a,
                                                         superadmin_token):
    """El superadmin global (company_id NULL) no tiene empresa que bloquear."""
    hs = _headers(superadmin_token)
    assert _set_status(client, hs, company_a["company_id"],
                       "suspended").status_code == 200
    # Su propio acceso sigue intacto.
    assert client.get("/api/superadmin/companies", headers=hs).status_code == 200
    assert client.get("/api/superadmin/metrics", headers=hs).status_code == 200


# ---------------------------------------------------------------------------
# Superficie superadmin: RBAC y validaciones
# ---------------------------------------------------------------------------


def test_superadmin_endpoints_reject_non_superadmin(client, company_a,
                                                     company_b):
    """company_admin (y cualquier otro rol) recibe 403 en toda la superficie."""
    ha = _headers(company_a["access_token"])
    endpoints = [
        ("patch", f"/api/superadmin/companies/{company_a['company_id']}/status"),
        ("get", "/api/superadmin/users"),
        ("get", "/api/superadmin/metrics"),
    ]
    for method, url in endpoints:
        r = getattr(client, method)(url, headers=ha)
        assert r.status_code == 403, f"{method} {url} → {r.status_code}"


def test_superadmin_endpoints_require_auth(client):
    """Sin token: 401 (HTTPBearer auto_error=False → 401 en get_current_user)."""
    assert client.get("/api/superadmin/users").status_code == 401
    assert client.get("/api/superadmin/metrics").status_code == 401
    assert client.patch("/api/superadmin/companies/x/status",
                        json={"status": "active"}).status_code == 401


def test_set_company_status_unknown_company_404(client, superadmin_token):
    hs = _headers(superadmin_token)
    r = _set_status(client, hs, "no-existe-123", "suspended")
    assert r.status_code == 404


def test_set_company_status_invalid_value_422(client, company_a,
                                               superadmin_token):
    hs = _headers(superadmin_token)
    r = _set_status(client, hs, company_a["company_id"], "deleted")
    assert r.status_code == 422


def test_status_transition_is_audited(client, company_a, superadmin_token):
    """Cada cambio de estado queda en la auditoría global (append-only)."""
    hs = _headers(superadmin_token)
    assert _set_status(client, hs, company_a["company_id"],
                       "suspended").status_code == 200
    assert _set_status(client, hs, company_a["company_id"],
                       "active").status_code == 200

    r = client.get("/api/audit/logs", headers=hs,
                   params={"action": "superadmin.company_status_changed",
                           "limit": 200})
    assert r.status_code == 200, r.text
    entries = [e for e in r.json()
               if e["entity_id"] == company_a["company_id"]]
    details = {e["detail"] for e in entries}
    assert "active→suspended" in details
    assert "suspended→active" in details


# ---------------------------------------------------------------------------
# Visión global: usuarios y métricas
# ---------------------------------------------------------------------------


def test_superadmin_lists_users_globally_and_filters(client, company_a,
                                                     company_b, superadmin_token):
    hs = _headers(superadmin_token)
    r = client.get("/api/superadmin/users", headers=hs)
    assert r.status_code == 200, r.text
    everyone = r.json()
    emails = {u["email"] for u in everyone}
    # Incluye al superadmin global (company_name None) y admins de ambas empresas.
    assert company_a["email"] in emails
    assert company_b["email"] in emails
    assert any(u["company_name"] is None for u in everyone)

    # Filtro por empresa: solo los usuarios de esa empresa.
    r = client.get("/api/superadmin/users", headers=hs,
                   params={"company_id": company_a["company_id"]})
    assert r.status_code == 200, r.text
    filtered = r.json()
    assert filtered, "debe listar al menos al admin de la empresa A"
    assert all(u["company_id"] == company_a["company_id"] for u in filtered)
    assert all(u["company_name"] == "Empresa A SRL" for u in filtered)
    assert company_b["email"] not in {u["email"] for u in filtered}


def test_platform_metrics_consistency(client, company_a, company_b,
                                       superadmin_token):
    hs = _headers(superadmin_token)
    r = client.get("/api/superadmin/metrics", headers=hs)
    assert r.status_code == 200, r.text
    data = r.json()
    # Consistencia interna de los agregados.
    assert data["companies_total"] == sum(data["companies_by_status"].values())
    assert data["loans_total"] == sum(data["loans_by_status"].values())
    assert 0 <= data["users_active"] <= data["users_total"]
    # Al menos las empresas de test están contabilizadas como activas.
    assert data["companies_by_status"].get("active", 0) >= 2
    assert data["users_total"] >= 3  # superadmin + admin A + admin B


def test_metrics_reflect_suspension(client, superadmin_token):
    """Suspender una empresa mueve el conteo de suspended en métricas."""
    hs = _headers(superadmin_token)
    before = client.get("/api/superadmin/metrics", headers=hs).json()

    # Empresa desechable creada vía superadmin para este test.
    r = client.post("/api/superadmin/companies", headers=hs, json={
        "name": "Tenant Fase 16", "rnc": "1-99-00000-0", "currency": "DOP",
        "admin_email": _unique_email("f16-tenant", None),
        "admin_password": "Secreta789!", "admin_full_name": "Owner"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]

    assert _set_status(client, hs, cid, "suspended").status_code == 200
    after = client.get("/api/superadmin/metrics", headers=hs).json()
    assert after["companies_by_status"].get("suspended", 0) == \
        before["companies_by_status"].get("suspended", 0) + 1
    assert after["companies_total"] == before["companies_total"] + 1