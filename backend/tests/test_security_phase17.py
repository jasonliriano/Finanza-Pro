"""Fase 17: Seguridad / Auditoría.

Cubre:
- Inmutabilidad de la tabla audit_logs (guard ORM: UPDATE/DELETE → RuntimeError).
- RBAC del endpoint de consulta (audit_read: company_admin y auditor; resto 403).
- Filtros (actor/entity/action/rango de fechas), paginación y enriquecimiento
  de actor_email.
- Aislamiento multiempresa estricto + visión global del superadmin.
- Headers de seguridad en todas las respuestas (HSTS solo en production).
- Rate limiting (429) y revocación de refresh tokens al cambiar contraseña.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from tests.conftest import _unique_email, auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _create_client(client, h: dict) -> str:
    r = client.post("/api/clients", headers=h, json={
        "document_type": "cedula",
        "document_number": f"{uuid.uuid4().int % 10**11:011d}",
        "first_name": "Ana", "last_name": "Gómez"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# --------------------------------------------------------------------------
# Inmutabilidad de audit_logs
# --------------------------------------------------------------------------

def test_audit_log_immutable_orm_guard(client):
    """UPDATE y DELETE sobre AuditLog lanzan RuntimeError (append-only).

    Depende de la fixture ``client`` porque es la que crea las tablas
    (Base.metadata.create_all en el startup de la app).
    """
    from app.db import SessionLocal
    from app import models
    from app.models import utcnow

    with SessionLocal() as db:
        probe = models.AuditLog(company_id=None, actor_id=None,
                                action="test.immutable_probe", entity=None,
                                entity_id=None, detail=None, ip_address=None,
                                created_at=utcnow())
        db.add(probe)
        db.commit()  # INSERT permitido
        probe_id = probe.id

    # UPDATE bloqueado por el guard ORM.
    with SessionLocal() as db:
        row = db.get(models.AuditLog, probe_id)
        assert row is not None
        row.detail = "intento de modificación"
        with pytest.raises(RuntimeError):
            db.flush()
        db.rollback()

    # La fila sigue intacta tras el rollback del flush fallido.
    with SessionLocal() as db:
        row = db.get(models.AuditLog, probe_id)
        assert row is not None
        assert row.detail is None

        # DELETE también bloqueado.
        db.delete(row)
        with pytest.raises(RuntimeError):
            db.flush()
        db.rollback()

    with SessionLocal() as db:
        assert db.get(models.AuditLog, probe_id) is not None


# --------------------------------------------------------------------------
# RBAC del endpoint de auditoría
# --------------------------------------------------------------------------

def test_audit_read_requires_permission(client, company_a, request):
    ha = _headers(company_a["access_token"])
    # company_admin tiene audit_read → 200.
    r = client.get("/api/audit/logs", headers=ha)
    assert r.status_code == 200, r.text

    # cashier NO tiene audit_read → 403.
    caja_email = _unique_email("caja-audit", request)
    r = client.post("/api/users", headers=ha, json={
        "email": caja_email, "password": "Cajera123!",
        "full_name": "Cajera Audit", "role": "cashier"})
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login",
                        json={"email": caja_email, "password": "Cajera123!"})
    assert login.status_code == 200, login.text
    hc = _headers(login.json()["access_token"])
    assert client.get("/api/audit/logs", headers=hc).status_code == 403

    # auditor SÍ tiene audit_read → 200.
    aud_email = _unique_email("auditor-audit", request)
    r = client.post("/api/users", headers=ha, json={
        "email": aud_email, "password": "Auditor123!",
        "full_name": "Auditor Uno", "role": "auditor"})
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login",
                        json={"email": aud_email, "password": "Auditor123!"})
    assert login.status_code == 200, login.text
    assert client.get("/api/audit/logs",
                      headers=_headers(login.json()["access_token"])
                      ).status_code == 200


# --------------------------------------------------------------------------
# Filtros, enriquecimiento y paginación
# --------------------------------------------------------------------------

def test_audit_filters_entity_actor_and_email(client, company_a):
    ha = _headers(company_a["access_token"])
    client_id = _create_client(client, ha)  # genera client.created

    # Filtro por entity + entity_id.
    r = client.get("/api/audit/logs", headers=ha, params={
        "entity": "client", "entity_id": client_id})
    assert r.status_code == 200, r.text
    rows = r.json()
    assert rows, "debe existir al menos una entrada client.created"
    assert all(row["entity"] == "client" and row["entity_id"] == client_id
               for row in rows)
    # actor_email enriquecido con el email del admin de la empresa.
    assert any(row["actor_email"] == company_a["email"] for row in rows)

    # Filtro por actor_id (el admin de company_a).
    me = client.get("/api/auth/me", headers=ha)
    assert me.status_code == 200
    actor_id = me.json()["id"]
    r = client.get("/api/audit/logs", headers=ha, params={"actor_id": actor_id})
    assert r.status_code == 200
    rows = r.json()
    assert rows
    assert all(row["actor_id"] == actor_id for row in rows)

    # Filtro por acción inexistente → lista vacía.
    r = client.get("/api/audit/logs", headers=ha,
                    params={"action": "no.existe.accion"})
    assert r.status_code == 200
    assert r.json() == []


def test_audit_date_range_filter(client, company_a):
    ha = _headers(company_a["access_token"])
    _create_client(client, ha)  # entrada creada ahora (UTC)
    today = datetime.now(timezone.utc).date().isoformat()

    # Rango que incluye hoy → debe traer entradas.
    r = client.get("/api/audit/logs", headers=ha, params={
        "entity": "client", "date_from": today, "date_to": today})
    assert r.status_code == 200
    assert r.json(), "el rango de hoy debe incluir las entradas actuales"

    # date_from en el futuro → vacío.
    from datetime import date, timedelta
    tomorrow = (date.fromisoformat(today) + timedelta(days=1)).isoformat()
    r = client.get("/api/audit/logs", headers=ha, params={
        "entity": "client", "date_from": tomorrow})
    assert r.status_code == 200
    assert r.json() == []


def test_audit_pagination_and_order(client, company_a):
    ha = _headers(company_a["access_token"])
    r1 = client.get("/api/audit/logs", headers=ha,
                     params={"limit": 1, "offset": 0})
    assert r1.status_code == 200
    page1 = r1.json()
    assert len(page1) <= 1

    r2 = client.get("/api/audit/logs", headers=ha,
                     params={"limit": 1, "offset": 1})
    assert r2.status_code == 200
    page2 = r2.json()

    # Orden created_at descendente (más reciente primero), sin duplicados.
    r_all = client.get("/api/audit/logs", headers=ha, params={"limit": 50})
    assert r_all.status_code == 200
    all_rows = r_all.json()
    if len(all_rows) >= 2:
        times = [row["created_at"] for row in all_rows]
        assert times == sorted(times, reverse=True)
    if page1 and page2:
        assert page1[0]["id"] != page2[0]["id"]


def test_reading_audit_does_not_create_entries(client, company_a):
    """Consultar auditoría NO genera entradas (evita recursión/ruido)."""
    ha = _headers(company_a["access_token"])
    me = client.get("/api/auth/me", headers=ha)
    actor_id = me.json()["id"]
    r1 = client.get("/api/audit/logs", headers=ha,
                     params={"actor_id": actor_id, "limit": 200})
    n1 = len(r1.json())
    client.get("/api/audit/logs", headers=ha,
               params={"actor_id": actor_id, "limit": 200})
    r2 = client.get("/api/audit/logs", headers=ha,
                     params={"actor_id": actor_id, "limit": 200})
    assert len(r2.json()) == n1


# --------------------------------------------------------------------------
# Aislamiento multiempresa + visión del superadmin
# --------------------------------------------------------------------------

def test_audit_company_isolation(client, company_a, company_b, superadmin_token):
    ha = _headers(company_a["access_token"])
    hb = _headers(company_b["access_token"])

    # Empresa B genera actividad propia.
    _create_client(client, hb)

    # A solo ve entradas de su empresa.
    ra = client.get("/api/audit/logs", headers=ha, params={"limit": 200})
    assert ra.status_code == 200
    rows_a = ra.json()
    assert rows_a  # login/registro ya generaron entradas
    assert all(row["company_id"] == company_a["company_id"] for row in rows_a)

    # B tampoco ve las de A.
    rb = client.get("/api/audit/logs", headers=hb, params={"limit": 200})
    assert rb.status_code == 200
    assert all(row["company_id"] == company_b["company_id"] for row in rb.json())

    # Superadmin: filtrado explícito por company_id.
    hs = _headers(superadmin_token)
    rs = client.get("/api/audit/logs", headers=hs, params={
        "company_id": company_b["company_id"], "limit": 200})
    assert rs.status_code == 200
    rows_b = rs.json()
    assert rows_b
    assert all(row["company_id"] == company_b["company_id"] for row in rows_b)

    # Superadmin sin filtro: ve empresas distintas (visión global).
    r_all = client.get("/api/audit/logs", headers=hs, params={"limit": 200})
    assert r_all.status_code == 200
    companies = {row["company_id"] for row in r_all.json()}
    assert company_a["company_id"] in companies
    assert company_b["company_id"] in companies


# --------------------------------------------------------------------------
# Headers de seguridad y HSTS
# --------------------------------------------------------------------------

def test_security_headers_present(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    # En entorno de test NO debe haber HSTS.
    assert "strict-transport-security" not in r.headers


def test_hsts_only_in_production(client):
    from app.config import settings
    original = settings.environment
    try:
        settings.environment = "production"
        r = client.get("/api/health")
        assert r.status_code == 200
        assert (r.headers.get("strict-transport-security")
                == "max-age=31536000; includeSubDomains")
    finally:
        settings.environment = original
    # Restaurado: sin HSTS de nuevo.
    r = client.get("/api/health")
    assert "strict-transport-security" not in r.headers


def test_security_headers_on_429(client):
    """El rate limiting (capa interna) no se salta los headers de seguridad."""
    import app.main as main_mod
    original = main_mod.limiter.per_minute
    main_mod.limiter._hits.clear()
    try:
        main_mod.limiter.per_minute = 2
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health").status_code == 200
        r = client.get("/api/health")
        assert r.status_code == 429
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
    finally:
        main_mod.limiter.per_minute = original
        main_mod.limiter._hits.clear()


# --------------------------------------------------------------------------
# Login con email desconocido y revocación por cambio de contraseña
# --------------------------------------------------------------------------

def test_login_unknown_email_unauthorized_and_audited(client, request,
                                                        superadmin_token):
    email = _unique_email("fantasma", request)
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "cualquiera123"})
    assert r.status_code == 401

    # Queda registrada con actor NULL (aislado de cualquier empresa).
    hs = _headers(superadmin_token)
    r = client.get("/api/audit/logs", headers=hs,
                    params={"action": "auth.login_failed", "limit": 200})
    assert r.status_code == 200
    rows = r.json()
    assert rows
    assert any(row["actor_id"] is None and row["company_id"] is None
               for row in rows)


def test_password_change_revokes_refresh(client, company_a):
    ha = _headers(company_a["access_token"])
    login = client.post("/api/auth/login", json={
        "email": company_a["email"], "password": company_a["password"]})
    assert login.status_code == 200, login.text
    old_refresh = login.json()["refresh_token"]

    # Cambio de contraseña → 204 y revocación de TODOS los refresh tokens.
    r = client.post("/api/auth/change-password", headers=ha, json={
        "current_password": company_a["password"],
        "new_password": "NuevaClave123!"})
    assert r.status_code == 204, r.text

    # El refresh viejo queda inservible.
    r = client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert r.status_code == 401

    # Login con la nueva contraseña funciona; con la vieja no.
    r = client.post("/api/auth/login", json={
        "email": company_a["email"], "password": "NuevaClave123!"})
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/login", json={
        "email": company_a["email"], "password": company_a["password"]})
    assert r.status_code == 401