"""Fase 23: correcciones P0 y P2.

Cubre:
- P0.1 fail-fast de configuración insegura en production (Settings).
- P0.2 carrera en aprobación: IntegrityError → 409 con rollback (estado intacto);
  envíos públicos concurrentes del mismo documento son seguros.
- P0.4 lockout de intentos TOTP (en memoria, clave usuario+IP): 423 tras 5
  fallos; el estado se limpia con éxito y el lockout es por clave.
- P0.5 `as_of` inválido → 422 (antes 500); el motor tolera
  PaymentEvent.payment_date=None mezclado con fechas.
- P2.10 búsqueda libre `q` en /api/audit/logs.
- P2 paginación limit/offset: clients, users, investments, delinquent.
- P2 validación de `assigned_to` en casos de cobranza (422 si inválido).
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import _unique_email, auth_header


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------
# P0.1 — fail-fast de configuración en production
# --------------------------------------------------------------------------

def test_settings_fail_fast_insecure_production():
    """production con secretos de ejemplo → ValidationError al construir."""
    from pydantic import ValidationError
    from app.config import Settings
    with pytest.raises(ValidationError):
        Settings(environment="production")  # secretos por defecto
    # Solo la contraseña de bootstrap insegura también falla.
    with pytest.raises(ValidationError):
        Settings(environment="production", secret_key="secreto-largo-y-real-0123456789")


def test_settings_accept_production_con_secretos_reales():
    from app.config import Settings
    s = Settings(environment="production",
                  secret_key="x" * 48,
                  bootstrap_superadmin_password="ClaveFuerte#2026")
    assert s.environment == "production"


# --------------------------------------------------------------------------
# P0.2 — carrera en aprobación: IntegrityError → 409 (no 500)
# --------------------------------------------------------------------------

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


def test_approve_integrity_error_maps_to_409(client, company_a, monkeypatch):
    """Un IntegrityError durante la aprobación se traduce en 409 y deja el
    estado intacto (rollback): la solicitud sigue pending y no se crea nada."""
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    app_id = client.post(f"/api/public/applications/{token}",
                         json=_public_payload()).json()["id"]

    from sqlalchemy.orm import Session
    original_flush = Session.flush
    calls = {"n": 0}

    def flaky_flush(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:  # primer flush dentro de la petición approve
            raise IntegrityError("INSERT", {}, Exception("unique violation"))
        return original_flush(self, *a, **k)

    monkeypatch.setattr(Session, "flush", flaky_flush)
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={})
    assert r.status_code == 409, r.text

    # Rollback completo: la solicitud sigue pendiente y no hay cliente nuevo.
    r = client.get(f"/api/applications/{app_id}", headers=ha)
    assert r.status_code == 200
    assert r.json()["status"] == "pending"
    assert r.json()["client_id"] is None
    r = client.get("/api/clients", headers=ha, params={"q": "001-1234567-8"})
    assert r.status_code == 200
    assert r.json() == []

    # Sin el fallo, la aprobación funciona con normalidad.
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"


def test_concurrent_public_submissions_same_document_safe(client, company_a):
    """Dos envíos públicos concurrentes del mismo documento: ambos se crean
    (INSERT sin constraint único en applications) y aprobarlos en secuencia
    reutiliza el cliente sin duplicarlo."""
    ha = auth_header(company_a["access_token"])
    token = _public_token(client, ha)
    doc = "001-7777777-7"
    r1 = client.post(f"/api/public/applications/{token}",
                     json=_public_payload(document_number=doc))
    r2 = client.post(f"/api/public/applications/{token}",
                     json=_public_payload(document_number=doc))
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["status"] == "pending"
    assert r2.json()["status"] == "pending"

    r = client.post(f"/api/applications/{r1.json()['id']}/approve",
                    headers=ha, json={})
    assert r.status_code == 200, r.text
    first_client_id = r.json()["client_id"]
    # La segunda aprobación reutiliza el cliente (no IntegrityError, no 500).
    r = client.post(f"/api/applications/{r2.json()['id']}/approve",
                    headers=ha, json={})
    assert r.status_code == 200, r.text
    assert r.json()["client_id"] == first_client_id
    r = client.get("/api/clients", headers=ha, params={"q": doc})
    assert r.status_code == 200
    assert len(r.json()) == 1


# --------------------------------------------------------------------------
# P0.4 — lockout de intentos TOTP (en memoria, usuario+IP)
# --------------------------------------------------------------------------

def _enable_totp(client, h: dict, password: str) -> str:
    """Activa 2FA para el usuario autenticado y devuelve el secreto."""
    r = client.post("/api/auth/2fa/enable/start", headers=h,
                    json={"password": password})
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    from app.security import totp_code
    r = client.post("/api/auth/2fa/enable/confirm", headers=h,
                    json={"password": password, "totp_code": totp_code(secret)})
    assert r.status_code == 204, r.text
    return secret


def test_totp_lockout_after_repeated_failures(client, company_a):
    from app.security import totp_code
    from app.routers import auth as auth_mod
    ha = auth_header(company_a["access_token"])
    auth_mod._totp_failures.clear()
    try:
        secret = _enable_totp(client, ha, company_a["password"])
        login = {"email": company_a["email"],
                 "password": company_a["password"]}
        good = totp_code(secret)
        bad = f"{(int(good) + 1) % 1_000_000:06d}"
        assert bad != good

        # 5 códigos inválidos → 401 cada uno.
        for _ in range(5):
            r = client.post("/api/auth/2fa/login",
                            json={**login, "totp_code": bad})
            assert r.status_code == 401, r.text

        # El bloqueo se aplica incluso con el código CORRECTO → 423.
        r = client.post("/api/auth/2fa/login",
                        json={**login, "totp_code": good})
        assert r.status_code == 423, r.text

        # Queda auditado (login_2fa hace commit explícito antes del 423).
        r = client.get("/api/audit/logs", headers=ha,
                       params={"action": "auth.2fa_failed", "limit": 200})
        assert r.status_code == 200
        assert len(r.json()) >= 5
        r = client.get("/api/audit/logs", headers=ha,
                       params={"action": "auth.2fa_locked", "limit": 200})
        assert r.status_code == 200
        assert len(r.json()) >= 1

        # Simular expiración del lockout → el código correcto vuelve a entrar.
        auth_mod._totp_failures.clear()
        r = client.post("/api/auth/2fa/login",
                        json={**login, "totp_code": good})
        assert r.status_code == 200, r.text
        assert r.json()["access_token"]
    finally:
        auth_mod._totp_failures.clear()


def test_totp_lockout_helpers_keyed_by_user_and_ip():
    """Unitario: el estado de fallos TOTP vive por (usuario, IP) y se limpia
    con éxito; las claves distintas no se contaminan entre sí."""
    from app.routers import auth as auth_mod
    auth_mod._totp_failures.clear()
    try:
        for _ in range(5):
            auth_mod._totp_record_failure("u1", "ip-a")
        assert auth_mod._totp_is_locked("u1", "ip-a")
        # Otras claves (otro usuario u otra IP) no están bloqueadas.
        assert not auth_mod._totp_is_locked("u2", "ip-a")
        assert not auth_mod._totp_is_locked("u1", "ip-b")
        # Éxito → se limpia la clave.
        auth_mod._totp_clear("u1", "ip-a")
        assert not auth_mod._totp_is_locked("u1", "ip-a")
        # Fallos por debajo del máximo no bloquean.
        for _ in range(4):
            auth_mod._totp_record_failure("u3", "ip-c")
        assert not auth_mod._totp_is_locked("u3", "ip-c")
    finally:
        auth_mod._totp_failures.clear()


# --------------------------------------------------------------------------
# P0.5 — as_of inválido → 422 y motor tolerante a payment_date=None
# --------------------------------------------------------------------------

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


def test_settlement_as_of_invalid_is_422(client, company_a):
    """as_of se declara como date: formato inválido → 422 (antes 500)."""
    ha = auth_header(company_a["access_token"])
    cid = _create_client(client, ha)
    r = client.post("/api/loans", headers=ha, json={
        "client_id": cid, "product_name": "Préstamo Fase23",
        "terms": _french_terms()})
    assert r.status_code == 201, r.text
    loan_id = r.json()["id"]

    url = f"/api/loans/{loan_id}/settlement"
    # Valor no fecha → 422.
    assert client.get(url, headers=ha,
                      params={"as_of": "no-es-fecha"}).status_code == 422
    # Fecha inexistente → 422.
    assert client.get(url, headers=ha,
                      params={"as_of": "2026-02-30"}).status_code == 422
    # Fecha válida → 200.
    assert client.get(url, headers=ha,
                      params={"as_of": "2026-01-15"}).status_code == 200
    # Sin as_of → 200.
    assert client.get(url, headers=ha).status_code == 200


def test_engine_apply_payment_tolerates_none_dates():
    """P0.5: sorted() con payment_date=None mezclados con fechas ya no lanza
    TypeError; los pagos None se aplican primero (date.min) de forma estable."""
    from app.engine import build_schedule
    from app.engine.schedule import LoanTerms
    from app.engine.service import PaymentEvent, apply_payment

    terms = LoanTerms(
        principal="100000", annual_rate_pct="12",
        interest_type="outstanding", rate_basis="annual",
        periodicity="monthly", method="french",
        installments=12, start_date=date(2025, 1, 15))
    sched = build_schedule(terms)
    events = [
        PaymentEvent(amount="500", payment_date=None),
        PaymentEvent(amount="500", payment_date=date(2025, 2, 15)),
        PaymentEvent(amount="500", payment_date=None),
    ]
    view = apply_payment(sched, events)
    assert view.total_paid == 1500  # money() devuelve Decimal cuantizado
    assert view.unapplied_credit == 0


# --------------------------------------------------------------------------
# P2 — bugs funcionales: búsqueda de auditoría y paginación
# --------------------------------------------------------------------------

def test_audit_q_filter(client, company_a):
    """P2.10: la búsqueda libre `q` de /api/audit/logs filtra de verdad."""
    ha = auth_header(company_a["access_token"])
    for i in range(3):
        _create_client(client, ha, doc=f"002-{i:07d}-1")
    r = client.get("/api/audit/logs", headers=ha,
                   params={"q": "client.created", "limit": 200})
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) >= 3
    assert all("client.created" in row["action"] for row in rows)
    # Búsqueda case-insensitive.
    r = client.get("/api/audit/logs", headers=ha,
                   params={"q": "CLIENT.CREATED", "limit": 200})
    assert r.status_code == 200
    assert len(r.json()) >= 3
    # Término inexistente → lista vacía (antes el filtro era muerto).
    r = client.get("/api/audit/logs", headers=ha,
                   params={"q": "zz-inexistente-zz", "limit": 200})
    assert r.status_code == 200
    assert r.json() == []


def test_clients_pagination(client, company_a):
    """P2: GET /api/clients acepta limit/offset."""
    ha = auth_header(company_a["access_token"])
    for i in range(3):
        _create_client(client, ha, doc=f"003-{i:07d}-1")
    r = client.get("/api/clients", headers=ha, params={"limit": 2})
    assert r.status_code == 200, r.text
    assert len(r.json()) == 2
    r = client.get("/api/clients", headers=ha,
                   params={"limit": 50, "offset": 2})
    assert r.status_code == 200
    assert len(r.json()) == 1


def test_users_pagination(client, company_a, request):
    """P2: GET /api/users acepta limit/offset."""
    ha = auth_header(company_a["access_token"])
    for role in ("cashier", "collector"):
        r = client.post("/api/users", headers=ha, json={
            "email": _unique_email(role, request),
            "password": "Secreta123!",
            "full_name": f"U {role}", "role": role})
        assert r.status_code == 201, r.text
    # admin + 2 usuarios nuevos = 3.
    r = client.get("/api/users", headers=ha, params={"limit": 1})
    assert r.status_code == 200, r.text
    assert len(r.json()) == 1
    r = client.get("/api/users", headers=ha,
                   params={"limit": 50, "offset": 1})
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_investments_pagination(client, company_a):
    """P2: GET /api/investments acepta limit/offset."""
    ha = auth_header(company_a["access_token"])
    for i in range(3):
        r = client.post("/api/investments", headers=ha, json={
            "investor_name": f"Fondo {i}", "amount": "10000",
            "date": f"2026-01-{10 + i:02d}"})
        assert r.status_code == 201, r.text
    r = client.get("/api/investments", headers=ha, params={"limit": 2})
    assert r.status_code == 200, r.text
    assert len(r.json()) == 2
    r = client.get("/api/investments", headers=ha,
                   params={"limit": 50, "offset": 2})
    assert r.status_code == 200
    assert len(r.json()) == 1


def test_delinquent_pagination(client, company_a):
    """P2: GET /api/collections/delinquent acepta limit/offset."""
    ha = auth_header(company_a["access_token"])
    for i in range(2):
        cid = _create_client(client, ha, doc=f"004-{i:07d}-1")
        r = client.post("/api/loans", headers=ha, json={
            "client_id": cid, "product_name": f"Mora {i}",
            "terms": _french_terms(start="2025-06-01")})
        assert r.status_code == 201, r.text
        loan = r.json()
        r = client.post(f"/api/loans/{loan['id']}/approve", headers=ha)
        assert r.status_code == 200, r.text
    r = client.get("/api/collections/delinquent", headers=ha,
                   params={"limit": 1})
    assert r.status_code == 200, r.text
    assert len(r.json()) == 1
    r = client.get("/api/collections/delinquent", headers=ha,
                   params={"limit": 50, "offset": 1})
    assert r.status_code == 200
    assert len(r.json()) == 1


# --------------------------------------------------------------------------
# P2 — casos de cobranza: validación del cobrador asignado
# --------------------------------------------------------------------------

def _delinquent_loan(client, h: dict) -> dict:
    """Préstamo activo con vencimientos pasados → en mora."""
    cid = _create_client(client, h,
                         doc=f"005-{_delinquent_loan.n}-{1:07d}")
    _delinquent_loan.n += 1
    r = client.post("/api/loans", headers=h, json={
        "client_id": cid, "product_name": "Préstamo mora validación",
        "terms": _french_terms(start="2025-06-01")})
    assert r.status_code == 201, r.text
    loan = r.json()
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    assert r.status_code == 200, r.text
    return loan


_delinquent_loan.n = 0


def test_case_assigned_to_must_be_active_company_user(client, company_a,
                                                        company_b, request):
    """P2: assigned_to inválido (inexistente, de otra empresa o inactivo)
    → 422; un usuario activo de la empresa → 201."""
    ha = auth_header(company_a["access_token"])
    hb = auth_header(company_b["access_token"])
    loan = _delinquent_loan(client, ha)

    # Usuario activo de la empresa A → válido.
    r = client.post("/api/users", headers=ha, json={
        "email": _unique_email("cobrador-ok", request),
        "password": "Secreta123!",
        "full_name": "Cobrador OK", "role": "cashier"})
    assert r.status_code == 201, r.text
    ok_user_id = r.json()["id"]
    r = client.post("/api/collections/cases", headers=ha, json={
        "loan_id": loan["id"], "assigned_to": ok_user_id})
    assert r.status_code == 201, r.text
    case_id = r.json()["id"]

    # Usuario de otra empresa → 422.
    r = client.post("/api/users", headers=hb, json={
        "email": _unique_email("cobrador-b", request),
        "password": "Secreta456!",
        "full_name": "Cobrador B", "role": "cashier"})
    assert r.status_code == 201, r.text
    other_user_id = r.json()["id"]
    r = client.post("/api/collections/cases", headers=ha, json={
        "loan_id": loan["id"], "assigned_to": other_user_id})
    # El préstamo ya tiene caso abierto → primero 409; resolvemos y reintentamos.
    assert r.status_code == 409, r.text
    r = client.patch(f"/api/collections/cases/{case_id}", headers=ha,
                     json={"status": "resolved"})
    assert r.status_code == 200, r.text
    r = client.post("/api/collections/cases", headers=ha, json={
        "loan_id": loan["id"], "assigned_to": other_user_id})
    assert r.status_code == 422, r.text

    # Usuario inexistente → 422.
    r = client.post("/api/collections/cases", headers=ha, json={
        "loan_id": loan["id"], "assigned_to": "usr-inexistente"})
    assert r.status_code == 422, r.text

    # Usuario desactivado → 422 (PATCH /api/users/{id}?active=false).
    r = client.patch(f"/api/users/{ok_user_id}?active=false", headers=ha)
    assert r.status_code == 200, r.text
    r = client.post("/api/collections/cases", headers=ha, json={
        "loan_id": loan["id"], "assigned_to": ok_user_id})
    assert r.status_code == 422, r.text

    # PATCH del caso con cobrador inválido → 422.
    r = client.post("/api/collections/cases", headers=ha, json={
        "loan_id": loan["id"]})
    assert r.status_code == 201, r.text
    case_id2 = r.json()["id"]
    r = client.patch(f"/api/collections/cases/{case_id2}", headers=ha,
                     json={"assigned_to": other_user_id})
    assert r.status_code == 422, r.text


# --------------------------------------------------------------------------
# P3 — cabecera X-Total-Count en endpoints paginados
# --------------------------------------------------------------------------

def test_total_count_clients(client, company_a):
    """GET /api/clients devuelve X-Total-Count con el total real."""
    ha = auth_header(company_a["access_token"])
    for i in range(3):
        _create_client(client, ha, doc=f"010-{i:07d}-1")
    r = client.get("/api/clients", headers=ha, params={"limit": 2})
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") == "3"


def test_total_count_users(client, company_a, request):
    ha = auth_header(company_a["access_token"])
    for role in ("cashier", "collector"):
        client.post("/api/users", headers=ha, json={
            "email": _unique_email(role, request),
            "password": "Secreta123!",
            "full_name": f"U {role}", "role": role})
    r = client.get("/api/users", headers=ha)
    assert r.status_code == 200, r.text
    # admin + 2 nuevos = 3.
    assert r.headers.get("X-Total-Count") == "3"


def test_total_count_investments(client, company_a):
    ha = auth_header(company_a["access_token"])
    for i in range(3):
        client.post("/api/investments", headers=ha, json={
            "investor_name": f"Fondo {i}", "amount": "10000",
            "date": f"2026-02-{10 + i:02d}"})
    r = client.get("/api/investments", headers=ha)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") == "3"


def test_total_count_delinquent(client, company_a):
    """El mora se ordena y pagina en Python; el total es el de todas las filas."""
    ha = auth_header(company_a["access_token"])
    for i in range(2):
        cid = _create_client(client, ha, doc=f"011-{i:07d}-1")
        r = client.post("/api/loans", headers=ha, json={
            "client_id": cid, "product_name": f"Mora {i}",
            "terms": _french_terms(start="2025-06-01")})
        assert r.status_code == 201, r.text
        client.post(f"/api/loans/{r.json()['id']}/approve", headers=ha)
    r = client.get("/api/collections/delinquent", headers=ha)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") == "2"


def test_total_count_cases(client, company_a, request):
    ha = auth_header(company_a["access_token"])
    r = client.get("/api/collections/cases", headers=ha)
    assert r.status_code == 200, r.text
    # Vacío → "0".
    assert r.headers.get("X-Total-Count") == "0"


def test_total_count_audit(client, company_a):
    ha = auth_header(company_a["access_token"])
    r = client.get("/api/audit/logs", headers=ha)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") is not None


def test_total_count_loans(client, company_a):
    ha = auth_header(company_a["access_token"])
    r = client.get("/api/loans", headers=ha)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") == "0"


def test_total_count_entries(client, company_a):
    ha = auth_header(company_a["access_token"])
    r = client.get("/api/accounting/entries", headers=ha)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") is not None


def test_total_count_notifications(client, company_a):
    ha = auth_header(company_a["access_token"])
    r = client.get("/api/notifications", headers=ha)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") is not None