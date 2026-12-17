"""Fase 24: doble puerto — portal cliente (:3001) + panel proveedor (:3002).

Cubre:
- Auto-registro de cliente con código de invitación (válido/caducado/agotado/
  revocado/desconocido): el código se consume de forma atómica y un código
  inválido NUNCA crea usuario.
- RBAC de la configuración financiera (client→403, company_admin→200).
- Códigos de invitación: generar/listar/revocar (solo company_admin).
- Simulador del portal: usa EXCLUSIVAMENTE el config financiero de la
  empresa (tasa fija, método, periodicidad, redondeo) — sin persistencia.
- Solicitudes del portal: email forzado al del usuario, moneda de la
  empresa, condiciones fijadas por el servidor; aprobación pre-llena mora/
  gracia/redondeo desde el config.
- "Mis préstamos": vínculo email-derivado con aislamiento client↔client
  (404-isolation) y header X-Total-Count.
- Defaults de superadmin Fase 24 + salvaguarda anti lockout al desactivar
  la cuenta legacy superadmin@finanza.pro.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import InviteCode, User, UserRole
from tests.conftest import _unique_email, auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register_client(client, request, code: str, prefix: str = "cliente") -> dict:
    """Auto-registro de un cliente de portal; devuelve access token."""
    email = _unique_email(prefix, request)
    r = client.post("/api/portal/register", json={
        "code": code, "email": email,
        "password": "ClienteSecreta1!", "full_name": "Cliente Portal"})
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def _make_code(client, h_admin: dict, **body) -> str:
    """Genera un código de invitación como company_admin y devuelve el code."""
    r = client.post("/api/invite-codes", headers=h_admin,
                    json={"max_uses": 1, **body})
    assert r.status_code == 201, r.text
    return r.json()["code"]


def _settle_expired_code(code: str, when: datetime) -> None:
    """Fuerza caducidad directa en BD (el API rechaza expires_at pasado)."""
    with SessionLocal() as db:
        row = db.scalar(select(InviteCode).where(InviteCode.code == code))
        assert row is not None
        row.expires_at = when
        db.commit()


def _portal_application(**overrides) -> dict:
    base = {
        "document_type": "cedula",
        "document_number": "001-2468101-3",
        "first_name": "Ana",
        "last_name": "Gómez",
        "phone": "809-555-0200",
        "product_name": "Préstamo Portal",
        "amount": "50000",
        "installments": 6,
    }
    base.update(overrides)
    return base


# --------------------------------------------------------------------------
# Auto-registro con código de invitación
# --------------------------------------------------------------------------

def test_portal_register_valid_code_creates_client(client, company_a, request):
    h_admin = auth_header(company_a["access_token"])
    code = _make_code(client, h_admin)
    token = _register_client(client, request, code)
    # El token funciona: el usuario es de la empresa del código.
    me = client.get("/api/auth/me", headers=_headers(token))
    assert me.status_code == 200
    assert me.json()["company_id"] == company_a["company_id"]
    assert me.json()["role"] == "client"
    # El código se consumó exactamente una vez.
    r = client.get("/api/invite-codes", headers=h_admin)
    assert r.status_code == 200
    assert r.json()[0]["uses"] == 1


def test_portal_register_unknown_code_404_no_user(client, company_a, request):
    r = client.post("/api/portal/register", json={
        "code": "codigo-inexistente-000000",
        "email": _unique_email("fantasma", request),
        "password": "ClienteSecreta1!", "full_name": "Fantasma"})
    assert r.status_code == 404
    # Un código inválido NUNCA crea usuario.
    with SessionLocal() as db:
        assert db.scalar(select(User).where(
            User.email == _unique_email("fantasma", request))) is None


def test_portal_register_expired_code_410(client, company_a, request):
    h_admin = auth_header(company_a["access_token"])
    code = _make_code(client, h_admin)
    _settle_expired_code(code, datetime.now(timezone.utc) - timedelta(days=1))
    r = client.post("/api/portal/register", json={
        "code": code, "email": _unique_email("caducado", request),
        "password": "ClienteSecreta1!", "full_name": "Caducado"})
    assert r.status_code == 410


def test_portal_register_exhausted_code_409(client, company_a, request):
    """max_uses=1: el primer registro consume; el segundo recibe 409."""
    h_admin = auth_header(company_a["access_token"])
    code = _make_code(client, h_admin, max_uses=1)
    assert _register_client(client, request, code)  # 201
    r = client.post("/api/portal/register", json={
        "code": code, "email": _unique_email("segundo", request),
        "password": "ClienteSecreta1!", "full_name": "Segundo"})
    assert r.status_code == 409


def test_portal_register_revoked_code_403(client, company_a, request):
    h_admin = auth_header(company_a["access_token"])
    code = _make_code(client, h_admin)
    # Localizar el id del código y revocarlo.
    r = client.get("/api/invite-codes", headers=h_admin)
    row = next(c for c in r.json() if c["code"] == code)
    r = client.post(f"/api/invite-codes/{row['id']}/revoke", headers=h_admin)
    assert r.status_code == 200
    assert r.json()["is_active"] is False
    r = client.post("/api/portal/register", json={
        "code": code, "email": _unique_email("revocado", request),
        "password": "ClienteSecreta1!", "full_name": "Revocado"})
    assert r.status_code == 403


def test_portal_register_duplicate_email_409(client, company_a, request):
    h_admin = auth_header(company_a["access_token"])
    code = _make_code(client, h_admin, max_uses=5)
    email = _unique_email("dup", request)
    payload = {"code": code, "email": email,
               "password": "ClienteSecreta1!", "full_name": "Dup Uno"}
    assert client.post("/api/portal/register", json=payload).status_code == 201
    assert client.post("/api/portal/register", json=payload).status_code == 409


# --------------------------------------------------------------------------
# RBAC configuración financiera + códigos (solo company_admin)
# --------------------------------------------------------------------------

def test_financial_settings_rbac(client, company_a, request):
    ha = auth_header(company_a["access_token"])
    # company_admin: 200 GET/PUT.
    r = client.get("/api/settings/financial", headers=ha)
    assert r.status_code == 200, r.text
    assert r.json()["default_method"] == "french"  # default del modelo
    payload = {
        "default_method": "german",
        "default_round_strategy": "down",
        "default_periodicity": "monthly",
        "fixed_rate_pct": "18",
        "late_fee_daily_rate_pct": "0.05",
        "grace_days": 3,
    }
    r = client.put("/api/settings/financial", headers=ha, json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["fixed_rate_pct"] == "18"

    # Cliente de portal: 403 (no hay permiso company_admin).
    token = _register_client(client, request, _make_code(client, ha))
    r = client.get("/api/settings/financial",
                   headers=_headers(token))
    assert r.status_code == 403
    r = client.put("/api/settings/financial", headers=_headers(token),
                   json=payload)
    assert r.status_code == 403

    # Superadmin global: 403 (rol distinto de company_admin).
    from tests.conftest import SUPERADMIN_EMAIL, SUPERADMIN_PASSWORD
    r = client.post("/api/auth/login", json={
        "email": SUPERADMIN_EMAIL, "password": SUPERADMIN_PASSWORD})
    sa = r.json()["access_token"]
    assert client.get("/api/settings/financial",
                      headers=_headers(sa)).status_code == 403


def test_invite_codes_rbac_client_403(client, company_a, request):
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    assert client.get("/api/invite-codes",
                      headers=_headers(token)).status_code == 403
    assert client.post("/api/invite-codes", headers=_headers(token),
                      json={"max_uses": 1}).status_code == 403


def test_create_invite_code_rejects_past_expires(client, company_a):
    ha = auth_header(company_a["access_token"])
    r = client.post("/api/invite-codes", headers=ha, json={
        "max_uses": 1,
        "expires_at": "2020-01-01T00:00:00Z"})
    assert r.status_code == 422


# --------------------------------------------------------------------------
# Simulador del portal: usa el config de la empresa, sin persistencia
# --------------------------------------------------------------------------

def test_simulate_uses_company_financial_settings(client, company_a, request):
    from decimal import Decimal
    from app.engine import LoanTerms, build_schedule, terms_to_dict

    ha = auth_header(company_a["access_token"])
    r = client.put("/api/settings/financial", headers=ha, json={
        "default_method": "french",
        "default_round_strategy": "half_up",
        "default_periodicity": "monthly",
        "fixed_rate_pct": "12",
        "late_fee_daily_rate_pct": "0",
        "grace_days": 0})
    assert r.status_code == 200, r.text
    token = _register_client(client, request, _make_code(client, ha))
    ht = _headers(token)

    r = client.post("/api/portal/simulate", headers=ht, json={
        "amount": "100000", "installments": 12})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["currency"] == "DOP"  # moneda de la empresa, no del cliente

    # El simulador debe coincidir EXACTAMENTE con el motor usando el config.
    terms = LoanTerms(
        principal=Decimal("100000"),
        annual_rate_pct=Decimal("12"),
        interest_type="outstanding",
        rate_basis="annual",
        periodicity="monthly",
        method="french",
        installments=12,
        start_date=datetime.now(timezone.utc).date(),
    )
    sched = build_schedule(terms)
    assert body["total_interest"] == str(sched.total_interest)
    assert body["total_paid"] == str(sched.total_paid)
    assert len(body["lines"]) == 12
    # El motor cuantiza los decimales a 6 plazas: comparar por valor.
    assert Decimal(body["terms"]["annual_rate_pct"]) == Decimal("12")
    assert body["terms"]["method"] == "french"

    # Cambiar el config cambia la simulación (tasa fija del servidor).
    r = client.put("/api/settings/financial", headers=ha, json={
        "default_method": "french",
        "default_round_strategy": "half_up",
        "default_periodicity": "monthly",
        "fixed_rate_pct": "24",
        "late_fee_daily_rate_pct": "0",
        "grace_days": 0})
    assert r.status_code == 200
    r = client.post("/api/portal/simulate", headers=ht, json={
        "amount": "100000", "installments": 12})
    assert r.status_code == 200
    # Tasa más alta → más interés (comparar por valor, no como string).
    assert Decimal(r.json()["total_interest"]) > Decimal(
        body["total_interest"])

    # Sin persistencia: no se crearon solicitudes ni préstamos.
    r = client.get("/api/applications", headers=ha)
    assert r.status_code == 200 and r.json() == []


# --------------------------------------------------------------------------
# Solicitudes del portal + vínculo email-derivado + aislamiento
# --------------------------------------------------------------------------

def test_portal_application_forces_email_and_currency(client, company_a,
                                                       company_b, request):
    ha = auth_header(company_a["access_token"])
    token_a = _register_client(client, request, _make_code(client, ha))
    ht_a = _headers(token_a)

    # El cliente NO puede elegir condiciones financieras ni moneda: el
    # servidor las fija desde el config de la empresa.
    r = client.post("/api/portal/applications", headers=ht_a, json=(
        _portal_application()))
    assert r.status_code == 201, r.text
    app_out = r.json()
    assert app_out["currency"] == "DOP"  # Company.currency de la empresa A
    assert app_out["email"]  # forzado al email del usuario autenticado

    # La aprobación convierte la solicitud en préstamo y el cliente lo ve en
    # "mis préstamos" (vínculo email-derivado).
    r = client.post(f"/api/applications/{app_out['id']}/approve", headers=ha,
                    json={})
    assert r.status_code == 200, r.text
    loan_id = r.json()["loan_id"]

    r = client.get("/api/portal/my-loans", headers=ht_a)
    assert r.status_code == 200, r.text
    assert r.headers.get("x-total-count") == "1"
    loans = r.json()
    assert len(loans) == 1
    assert loans[0]["id"] == loan_id
    assert loans[0]["currency"] == "DOP"

    # Detalle vivo del préstamo propio.
    r = client.get(f"/api/portal/my-loans/{loan_id}", headers=ht_a)
    assert r.status_code == 200, r.text
    assert len(r.json()["lines"]) == 6

    # Aislamiento: el cliente de la OTRA empresa no ve nada (404-isolation).
    hb = auth_header(company_b["access_token"])
    token_b = _register_client(client, request,
                               _make_code(client, hb), prefix="cliente-b")
    r = client.get("/api/portal/my-loans", headers=_headers(token_b))
    assert r.status_code == 200
    assert r.json() == []
    r = client.get(f"/api/portal/my-loans/{loan_id}",
                   headers=_headers(token_b))
    assert r.status_code == 404


def test_approval_prefills_terms_from_company_settings(client, company_a,
                                                        request):
    """La aprobación pre-llena mora/gracia/redondeo desde el config de la
    empresa (las solicitudes del portal no llevan esas condiciones)."""
    from decimal import Decimal
    ha = auth_header(company_a["access_token"])
    r = client.put("/api/settings/financial", headers=ha, json={
        "default_method": "french",
        "default_round_strategy": "down",
        "default_periodicity": "monthly",
        "fixed_rate_pct": "12",
        "late_fee_daily_rate_pct": "0.1",
        "grace_days": 5})
    assert r.status_code == 200, r.text
    token = _register_client(client, request, _make_code(client, ha))
    r = client.post("/api/portal/applications", headers=_headers(token),
                    json=_portal_application())
    assert r.status_code == 201, r.text
    r = client.post(f"/api/applications/{r.json()['id']}/approve",
                    headers=ha, json={})
    assert r.status_code == 200, r.text
    loan_id = r.json()["loan_id"]

    with SessionLocal() as db:
        from app.models import Loan
        loan = db.get(Loan, loan_id)
        snap = loan.terms_snapshot
    assert snap["round_strategy"] == "down"
    # El motor cuantiza los decimales a 6 plazas: comparar por valor.
    assert Decimal(snap["late_fee_daily_rate_pct"]) == Decimal("0.1")
    assert snap["grace_days"] == 5
    assert Decimal(snap["annual_rate_pct"]) == Decimal("12")
    assert snap["installments"] == 6


# --------------------------------------------------------------------------
# Superadmin Fase 24: defaults + salvaguarda anti lockout
# --------------------------------------------------------------------------

def test_bootstrap_defaults_are_fase24():
    from app.config import (DEFAULT_BOOTSTRAP_PASSWORD,
                            DEFAULT_BOOTSTRAP_SUPERADMIN_EMAIL)
    assert DEFAULT_BOOTSTRAP_SUPERADMIN_EMAIL == "jasonliriano11@gmail.com"
    assert DEFAULT_BOOTSTRAP_PASSWORD == "mikejason1118"


def test_legacy_superadmin_deactivation_safeguard(client):
    """_deactivate_legacy_superadmin: desactiva superadmin@finanza.pro SOLO si
    hay otro superadmin activo; si es la única, la conserva (anti lockout).

    El fixture ``client`` inicializa el esquema de la BD temporal. El test
    deja la BD como la encontró (elimina los usuarios que crea y restaura
    el estado de los superadmin que desactiva).
    """
    from app.main import (LEGACY_BOOTSTRAP_EMAIL,
                          _deactivate_legacy_superadmin)
    from tests.conftest import SUPERADMIN_EMAIL
    assert LEGACY_BOOTSTRAP_EMAIL == "superadmin@finanza.pro"
    other = "otro-superadmin-safeguard@example.com"

    def _add_user(email: str) -> None:
        with SessionLocal() as db:
            if db.scalar(select(User).where(User.email == email)) is None:
                db.add(User(email=email, password_hash="x", full_name="T",
                            role=UserRole.superadmin, company_id=None,
                            is_active=True))
                db.commit()

    def _is_active(email: str) -> bool:
        with SessionLocal() as db:
            u = db.scalar(select(User).where(User.email == email))
            return bool(u and u.is_active)

    def _set_active(email: str, value: bool) -> None:
        with SessionLocal() as db:
            u = db.scalar(select(User).where(User.email == email))
            assert u is not None
            u.is_active = value
            db.commit()

    deactivated: list[str] = []  # superadmin desactivados en el caso 3
    try:
        _add_user(LEGACY_BOOTSTRAP_EMAIL)
        _add_user(other)

        # Caso 1: el bootstrap configurado ES la legacy → no se toca.
        with SessionLocal() as db:
            _deactivate_legacy_superadmin(db, LEGACY_BOOTSTRAP_EMAIL)
        assert _is_active(LEGACY_BOOTSTRAP_EMAIL)

        # Caso 2: legacy activa + otro superadmin activo → se desactiva.
        with SessionLocal() as db:
            _deactivate_legacy_superadmin(db, SUPERADMIN_EMAIL)
        assert not _is_active(LEGACY_BOOTSTRAP_EMAIL)

        # Caso 3 (salvaguarda anti lockout): si la legacy fuera la ÚNICA
        # superadmin activa, se conserva. Se desactivan temporalmente todos
        # los demás superadmin activos (incluido el bootstrap sembrado).
        with SessionLocal() as db:
            others = list(db.scalars(select(User).where(
                User.role == UserRole.superadmin,
                User.is_active.is_(True),
                User.email != LEGACY_BOOTSTRAP_EMAIL)))
            deactivated = [u.email for u in others]
            for u in others:
                u.is_active = False
            u = db.scalar(select(User).where(
                User.email == LEGACY_BOOTSTRAP_EMAIL))
            u.is_active = True
            db.commit()
            _deactivate_legacy_superadmin(db, SUPERADMIN_EMAIL)
        assert _is_active(LEGACY_BOOTSTRAP_EMAIL)
    finally:
        # Limpieza: restaura el estado de la BD (test_legacy_superadmin_
        # absent_in_fresh_db asume que la legacy no existe en una BD nueva).
        with SessionLocal() as db:
            for email in deactivated:
                u = db.scalar(select(User).where(User.email == email))
                if u is not None:
                    u.is_active = True
            for email in (LEGACY_BOOTSTRAP_EMAIL, other):
                u = db.scalar(select(User).where(User.email == email))
                if u is not None:
                    db.delete(u)
            db.commit()


def test_legacy_superadmin_absent_in_fresh_db(client):
    """En una BD nueva el seed Fase 24 siembra la cuenta nueva; la legacy
    superadmin@finanza.pro no existe (el desactivado es no-op)."""
    with SessionLocal() as db:
        assert db.scalar(select(User).where(
            User.email == "superadmin@finanza.pro")) is None
        u = db.scalar(select(User).where(
            User.email == "jasonliriano11@gmail.com"))
        assert u is not None and u.is_active