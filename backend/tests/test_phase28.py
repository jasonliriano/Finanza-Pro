"""Fase 6 (Fase 28): suplantación de empresa por el superadmin.

Cubre:
- POST /api/superadmin/impersonate: requiere superadmin (403), empresa
  desconocida (404 "Empresa no encontrada"), empresa suspendida/cerrada
  (403 "Empresa suspendida o cerrada").
- Paridad de alcance durante la suplantación: /api/auth/me devuelve el rol
  efectivo company_admin de la empresa objetivo; los datos de staff (usuarios,
  préstamos) quedan aislados a ESA empresa; los endpoints /api/superadmin/*
  (salvo exit) y los del portal dan 403; audit_read sí funciona.
- Refresh de la sesión de suplantación: conserva el alcance, rota solo ese
  token y NO toca el refresh token propio del superadmin.
- POST /api/superadmin/exit revoca los refresh tokens de suplantación; sin
  claim ``imp`` → 403 "No hay sesión de suplantación activa".
- Higiene: suplantar otra empresa revoca la sesión anterior (una sola activa
  por superadmin).
- Suspender la empresa objetivo corta el acceso de inmediato: la validación
  se hace contra BD en cada request, no se confía en las claims del JWT.
- Auditoría: impersonation_started/ended con company_id NULL, visibles solo
  para el superadmin global (invisibles para la vista company_admin).
"""
from __future__ import annotations

from tests.conftest import (SUPERADMIN_EMAIL, SUPERADMIN_PASSWORD,
                            auth_header)
from tests.test_phase25 import _make_staff_loan


def _impersonate(client, headers: dict, company_id: str):
    return client.post("/api/superadmin/impersonate", headers=headers,
                       json={"company_id": company_id})


# ---------------------------------------------------------------------------
# Guardias del endpoint de suplantación
# ------------------------------------------


def test_impersonate_requires_superadmin(client, company_a):
    """company_admin → 403 "Solo superadmin"; sin credenciales → 401."""
    r = _impersonate(client, auth_header(company_a["access_token"]),
                      company_a["company_id"])
    assert r.status_code == 403
    assert r.json()["detail"] == "Solo superadmin"

    r = client.post("/api/superadmin/impersonate", json={"company_id": "x"})
    assert r.status_code == 401
    assert r.json()["detail"] == "No autenticado"


def test_impersonate_unknown_company(client, superadmin_token):
    """Empresa inexistente → 404 "Empresa no encontrada" (sin fuga)."""
    r = _impersonate(client, auth_header(superadmin_token), "no-existe-01")
    assert r.status_code == 404
    assert r.json()["detail"] == "Empresa no encontrada"


def test_impersonate_suspended_company(client, superadmin_token, company_b):
    """Empresa suspendida o cerrada → 403, tanto al suplantar como después."""
    hs = auth_header(superadmin_token)
    r = client.patch(f"/api/superadmin/companies/{company_b['company_id']}/status",
                     headers=hs, json={"status": "suspended"})
    assert r.status_code == 200, r.text
    r = _impersonate(client, hs, company_b["company_id"])
    assert r.status_code == 403
    assert r.json()["detail"] == "Empresa suspendida o cerrada"

    # closed también bloquea la suplantación.
    r = client.patch(f"/api/superadmin/companies/{company_b['company_id']}/status",
                     headers=hs, json={"status": "closed"})
    assert r.status_code == 200, r.text
    r = _impersonate(client, hs, company_b["company_id"])
    assert r.status_code == 403
    assert r.json()["detail"] == "Empresa suspendida o cerrada"


# ---------------------------------------------------------------------------
# Alcance y aislamiento durante la suplantación
# ------------------------------------------


def test_impersonation_scope_parity(client, superadmin_token, company_a,
                                     company_b):
    """La vista transitoria da paridad company_admin aislada a la empresa A."""
    hs = auth_header(superadmin_token)
    r = _impersonate(client, hs, company_a["company_id"])
    assert r.status_code == 200, r.text
    hi = auth_header(r.json()["access_token"])

    # /api/auth/me refleja la vista transitoria (rol + empresa objetivo).
    me = client.get("/api/auth/me", headers=hi)
    assert me.status_code == 200
    assert me.json()["role"] == "company_admin"
    assert me.json()["company_id"] == company_a["company_id"]

    # Usuarios de staff: solo los de la empresa A.
    users = client.get("/api/users", headers=hi)
    assert users.status_code == 200
    emails = {u["email"] for u in users.json()}
    assert company_a["email"] in emails
    assert company_b["email"] not in emails

    # Préstamo creado durante la suplantación pertenece a A: visible para la
    # vista suplantada y 404 (aislamiento) para la empresa B.
    loan_id = _make_staff_loan(client, hi)
    assert client.get(f"/api/loans/{loan_id}", headers=hi).status_code == 200
    hb = auth_header(company_b["access_token"])
    assert client.get(f"/api/loans/{loan_id}", headers=hb).status_code == 404

    # audit_read funciona durante la suplantación (company_admin lo tiene).
    assert client.get("/api/audit/logs", headers=hi).status_code == 200


def test_impersonation_blocks_superadmin_and_portal(client, superadmin_token,
                                                    company_a):
    """super_router (salvo exit) y portal → 403 durante la suplantación."""
    hs = auth_header(superadmin_token)
    r = _impersonate(client, hs, company_a["company_id"])
    assert r.status_code == 200, r.text
    hi = auth_header(r.json()["access_token"])

    # Endpoints de plataforma: 403 "Solo superadmin".
    assert client.get("/api/superadmin/companies", headers=hi).status_code == 403
    assert client.get("/api/superadmin/metrics", headers=hi).status_code == 403
    assert client.get("/api/superadmin/users", headers=hi).status_code == 403

    # Portal cliente: 403 (company_admin no tiene portal_read).
    r = client.get("/api/portal/my-loans", headers=hi)
    assert r.status_code == 403
    assert r.json()["detail"] == "Sin permiso para esta operación"

    # Exit SÍ funciona durante la suplantación (no usa _require_superadmin).
    assert client.post("/api/superadmin/exit", headers=hi).status_code == 204


# ---------------------------------------------------------------------------
# Refresh y salida
# ------------------------------------------


def test_impersonation_refresh_preserves_scope(client, company_a):
    """El refresh de la sesión de suplantación conserva el alcance y deja
    intacto el refresh token propio del superadmin."""
    # Login fresco del superadmin para obtener su refresh token propio.
    r = client.post("/api/auth/login", json={
        "email": SUPERADMIN_EMAIL, "password": SUPERADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    sa_refresh = r.json()["refresh_token"]
    hs = auth_header(r.json()["access_token"])

    imp = _impersonate(client, hs, company_a["company_id"]).json()

    # Refresh de la sesión de suplantación: alcance conservado.
    r = client.post("/api/auth/refresh",
                    json={"refresh_token": imp["refresh_token"]})
    assert r.status_code == 200, r.text
    new_imp = r.json()
    me = client.get("/api/auth/me",
                    headers=auth_header(new_imp["access_token"]))
    assert me.status_code == 200
    assert me.json()["role"] == "company_admin"
    assert me.json()["company_id"] == company_a["company_id"]

    # El refresh viejo de suplantación quedó revocado (rotación).
    r = client.post("/api/auth/refresh",
                    json={"refresh_token": imp["refresh_token"]})
    assert r.status_code == 401
    assert r.json()["detail"] == "Refresh token inválido"

    # El refresh propio del superadmin sigue vivo: la rama de suplantación
    # no toca los tokens normales.
    r = client.post("/api/auth/refresh", json={"refresh_token": sa_refresh})
    assert r.status_code == 200, r.text
    me = client.get("/api/auth/me",
                    headers=auth_header(r.json()["access_token"]))
    assert me.json()["role"] == "superadmin"

    # LIMITACIÓN CONOCIDA Y ACEPTADA: el refresh normal del superadmin pasa
    # por _issue_tokens, que revoca TODOS sus refresh tokens activos —
    # incluida la sesión de suplantación en curso. Se documenta en
    # docs/DEVELOPMENT_PROGRESS.md; si se cambia, actualizar este assert.
    r = client.post("/api/auth/refresh",
                    json={"refresh_token": new_imp["refresh_token"]})
    assert r.status_code == 401


def test_exit_revokes_impersonation_session(client, superadmin_token,
                                             company_a):
    """Exit → 204 y revoca el refresh de suplantación; la sesión normal del
    superadmin queda intacta."""
    hs = auth_header(superadmin_token)
    imp = _impersonate(client, hs, company_a["company_id"]).json()
    hi = auth_header(imp["access_token"])

    r = client.post("/api/superadmin/exit", headers=hi)
    assert r.status_code == 204

    # El refresh token de suplantación ya no es válido.
    r = client.post("/api/auth/refresh",
                    json={"refresh_token": imp["refresh_token"]})
    assert r.status_code == 401
    assert r.json()["detail"] == "Refresh token inválido"

    # La sesión original del superadmin sigue funcionando.
    me = client.get("/api/auth/me", headers=hs)
    assert me.status_code == 200
    assert me.json()["role"] == "superadmin"


def test_exit_without_imp_claim(client, superadmin_token, company_a):
    """Exit sin claim ``imp`` → 403; sin credenciales → 401."""
    # Superadmin normal (sin suplantación activa).
    r = client.post("/api/superadmin/exit",
                    headers=auth_header(superadmin_token))
    assert r.status_code == 403
    assert r.json()["detail"] == "No hay sesión de suplantación activa"

    # company_admin tampoco tiene claim imp.
    r = client.post("/api/superadmin/exit",
                    headers=auth_header(company_a["access_token"]))
    assert r.status_code == 403
    assert r.json()["detail"] == "No hay sesión de suplantación activa"

    # Sin credenciales.
    r = client.post("/api/superadmin/exit")
    assert r.status_code == 401
    assert r.json()["detail"] == "No autenticado"


def test_reimpersonate_revokes_previous_session(client, superadmin_token,
                                                 company_a, company_b):
    """Higiene: solo una sesión de suplantación activa por superadmin."""
    hs = auth_header(superadmin_token)
    imp_a = _impersonate(client, hs, company_a["company_id"]).json()
    imp_b = _impersonate(client, hs, company_b["company_id"]).json()

    # La sesión anterior (A) quedó revocada al suplantar B.
    r = client.post("/api/auth/refresh",
                    json={"refresh_token": imp_a["refresh_token"]})
    assert r.status_code == 401

    # La sesión actual (B) funciona y apunta a la empresa correcta.
    r = client.post("/api/auth/refresh",
                    json={"refresh_token": imp_b["refresh_token"]})
    assert r.status_code == 200, r.text
    me = client.get("/api/auth/me",
                    headers=auth_header(r.json()["access_token"]))
    assert me.json()["role"] == "company_admin"
    assert me.json()["company_id"] == company_b["company_id"]


def test_suspension_cuts_impersonation_immediately(client, superadmin_token,
                                                    company_a):
    """Suspender la empresa objetivo corta el acceso al instante: la
    validación se hace contra BD en cada request, no por claims."""
    hs = auth_header(superadmin_token)
    imp = _impersonate(client, hs, company_a["company_id"]).json()
    hi = auth_header(imp["access_token"])
    assert client.get("/api/auth/me", headers=hi).status_code == 200

    # El token ORIGINAL del superadmin sigue vigente durante la suplantación
    # (es un JWT distinto, sin claim imp) y permite suspender la empresa.
    r = client.patch(
        f"/api/superadmin/companies/{company_a['company_id']}/status",
        headers=hs, json={"status": "suspended"})
    assert r.status_code == 200, r.text

    # El access token de suplantación deja de funcionar de inmediato.
    assert client.get("/api/auth/me", headers=hi).status_code == 403
    # Exit también se bloquea (la empresa ya no está activa).
    assert client.post("/api/superadmin/exit", headers=hi).status_code == 403


# ---------------------------------------------------------------------------
# Auditoría
# ------------------------------------------


def test_impersonation_audit_entries(client, superadmin_token, company_a):
    """impersonation_started/ended quedan auditados con company_id NULL:
    visibles solo para el superadmin global."""
    hs = auth_header(superadmin_token)
    imp = _impersonate(client, hs, company_a["company_id"]).json()
    hi = auth_header(imp["access_token"])

    # Durante la suplantación, las entradas de suplantación (company_id NULL)
    # son invisibles para la vista company_admin (aislamiento estricto).
    r = client.get("/api/audit/logs", headers=hi,
                   params={"action": "superadmin.impersonation_started"})
    assert r.status_code == 200
    assert r.json() == []

    client.post("/api/superadmin/exit", headers=hi)

    # El superadmin global las ve, filtrando por la empresa objetivo.
    r = client.get("/api/audit/logs", headers=hs, params={
        "action": "superadmin.impersonation_started",
        "entity_id": company_a["company_id"]})
    assert r.status_code == 200
    assert len(r.json()) >= 1

    r = client.get("/api/audit/logs", headers=hs, params={
        "action": "superadmin.impersonation_ended",
        "entity_id": company_a["company_id"]})
    assert r.status_code == 200
    assert len(r.json()) >= 1