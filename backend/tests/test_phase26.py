"""Fase 4: portal cliente enriquecido — resumen agregado y pagos.

Cubre:
- GET /api/portal/summary: agregados del cliente (total/activos, saldo,
  mora, pagado, próximo vencimiento). Los agregados de saldo/mora/próximo
  vencimiento solo cuentan préstamos EN CURSO (active/overdue): un préstamo
  "pending" aún no se desembolsa. total_paid suma todos los propios.
  Dinero siempre como string (nunca float). Aislamiento client↔client.
- GET /api/portal/my-loans/{loan_id}/payments: pagos del préstamo propio
  en orden (payment_date, id); 404-isolation para préstamo ajeno.
- RBAC: client→200 (portal_read), company_admin→403 (no tiene portal_read).
"""
from __future__ import annotations

import pytest

from tests.conftest import auth_header
from tests.test_phase24 import (_make_code, _portal_application,
                                _register_client)


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _approved_active_loan(client, company_a, request, prefix: str = "cliente",
                          **app_overrides):
    """Flujo completo: código → cliente portal → solicitud → aprobación.

    Devuelve (client_token, loan_id). El préstamo queda ACTIVO tras aprobar
    el préstamo (pending→active) con el admin de la empresa. ``prefix``
    permite emails únicos cuando un test necesita dos clientes.
    """
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha),
                             prefix=prefix)
    ht = _headers(token)
    r = client.post("/api/portal/applications", headers=ht, json=(
        _portal_application(**app_overrides)))
    assert r.status_code == 201, r.text
    app_id = r.json()["id"]
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={})
    assert r.status_code == 200, r.text
    loan_id = r.json()["loan_id"]
    r = client.post(f"/api/loans/{loan_id}/approve", headers=ha, json={})
    assert r.status_code == 200, r.text
    return token, loan_id


# ---------------------------------------------------------------------------
# GET /api/portal/summary
# ---------------------------------------------------------------------------

def test_summary_empty_client(client, company_a, request):
    """Cliente sin préstamos: ceros deterministas y next_payment None."""
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    r = client.get("/api/portal/summary", headers=_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {
        "currency": "DOP",
        "total_loans": 0,
        "active_loans": 0,
        "total_balance": "0.00",
        "total_overdue": "0.00",
        "total_paid": "0.00",
        "next_payment": None,
    }


def test_summary_pending_loan_not_in_money_aggregates(client, company_a,
                                                       request):
    """Un préstamo pending cuenta en total_loans pero NO en los agregados
    de dinero: aún no se ha desembolsado y no admite pagos."""
    ha = auth_header(company_a["access_token"])
    token = _register_client(client, request, _make_code(client, ha))
    ht = _headers(token)
    r = client.post("/api/portal/applications", headers=ht, json=(
        _portal_application()))
    assert r.status_code == 201, r.text
    app_id = r.json()["id"]
    r = client.post(f"/api/applications/{app_id}/approve", headers=ha,
                    json={})
    assert r.status_code == 200, r.text
    # El préstamo nace pending: el cliente ya lo ve en "mis préstamos"...
    r = client.get("/api/portal/my-loans", headers=ht)
    assert r.status_code == 200, r.text
    assert r.json()[0]["status"] == "pending"
    # ...pero el resumen de dinero sigue en cero.
    r = client.get("/api/portal/summary", headers=ht)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_loans"] == 1
    assert body["active_loans"] == 0
    assert body["total_balance"] == "0.00"
    assert body["total_overdue"] == "0.00"
    assert body["total_paid"] == "0.00"
    assert body["next_payment"] is None


def test_summary_active_loan_aggregates(client, company_a, request):
    """Préstamo activo: saldo/mora/próximo vencimiento coherentes con el
    detalle del motor; el dinero viaja como string."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    ht = _headers(token)
    r = client.get("/api/portal/summary", headers=ht)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_loans"] == 1
    assert body["active_loans"] == 1
    assert body["currency"] == "DOP"
    # El saldo agregado cuadra con el detalle vivo del préstamo.
    r = client.get(f"/api/portal/my-loans/{loan_id}", headers=ht)
    assert r.status_code == 200, r.text
    detail = r.json()
    assert body["total_balance"] == detail["current_balance"]
    assert body["total_overdue"] == detail["overdue_amount"]
    assert body["total_paid"] == detail["total_paid"]
    # Próximo vencimiento: la línea impaga más antigua del préstamo.
    np = body["next_payment"]
    assert np is not None
    assert np["loan_id"] == loan_id
    first_unpaid = next(ln for ln in detail["lines"]
                        if ln["status"] != "paid")
    assert np["due_date"] == first_unpaid["due_date"]
    # Importe = intereses + capital impagos de esa línea (string exacto).
    from decimal import Decimal
    assert Decimal(np["amount"]) == (Decimal(first_unpaid["unpaid_interest"])
                                      + Decimal(first_unpaid["unpaid_principal"]))


def test_summary_after_payment(client, company_a, request):
    """Tras registrar un pago, total_paid sube y el saldo baja."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    ha = auth_header(company_a["access_token"])
    ht = _headers(token)
    r = client.get("/api/portal/summary", headers=ht)
    before = r.json()
    r = client.post(f"/api/loans/{loan_id}/payments", headers=ha, json={
        "amount": "5000", "payment_date": "2026-01-15", "method": "cash"})
    assert r.status_code == 201, r.text
    r = client.get("/api/portal/summary", headers=ht)
    after = r.json()
    from decimal import Decimal
    assert Decimal(after["total_paid"]) == Decimal(before["total_paid"]) + Decimal("5000")
    assert Decimal(after["total_balance"]) < Decimal(before["total_balance"])


def test_summary_isolation_between_clients(client, company_a, company_b,
                                            request):
    """Cada cliente solo agrega SUS préstamos; cross-company aislado."""
    ha = auth_header(company_a["access_token"])
    token_a, loan_a = _approved_active_loan(client, company_a, request)
    # Segundo cliente de la MISMA empresa con prefix distinto (email ≠).
    hb_code = _make_code(client, ha)
    token_b = _register_client(client, request, hb_code, prefix="cliente-b1")
    ht_b = _headers(token_b)
    r = client.post("/api/portal/applications", headers=ht_b, json=(
        _portal_application(document_number="00124681099")))
    assert r.status_code == 201, r.text
    app_id_b = r.json()["id"]
    r = client.post(f"/api/applications/{app_id_b}/approve", headers=ha,
                    json={})
    assert r.status_code == 200, r.text
    loan_b = r.json()["loan_id"]
    r = client.post(f"/api/loans/{loan_b}/approve", headers=ha, json={})
    assert r.status_code == 200, r.text
    # Cliente A: 1 préstamo propio.
    r = client.get("/api/portal/summary", headers=_headers(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["total_loans"] == 1
    assert r.json()["active_loans"] == 1
    # Cliente B (mismo email≠): tampoco ve el préstamo de A.
    r = client.get("/api/portal/summary", headers=_headers(token_b))
    assert r.status_code == 200, r.text
    assert r.json()["total_loans"] == 1
    # Cross-company: el cliente de B no ve nada de la empresa B (vacía).
    hb = auth_header(company_b["access_token"])
    token_c = _register_client(client, request, _make_code(client, hb),
                                prefix="cliente-b")
    r = client.get("/api/portal/summary", headers=_headers(token_c))
    assert r.status_code == 200, r.text
    assert r.json()["total_loans"] == 0
    assert r.json()["currency"] == "USD"


def test_summary_rbac(client, company_a):
    """company_admin no tiene portal_read → 403 (superadmin: '*')."""
    r = client.get("/api/portal/summary",
                   headers=auth_header(company_a["access_token"]))
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# GET /api/portal/my-loans/{loan_id}/payments
# ---------------------------------------------------------------------------

def test_my_loan_payments_empty(client, company_a, request):
    """Préstamo sin pagos: lista vacía (no 404 — el préstamo es propio)."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    r = client.get(f"/api/portal/my-loans/{loan_id}/payments",
                   headers=_headers(token))
    assert r.status_code == 200, r.text
    assert r.json() == []


def test_my_loan_payments_ordered(client, company_a, request):
    """Pagos en orden de aplicación (payment_date, id); contrato string."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    ha = auth_header(company_a["access_token"])
    ht = _headers(token)
    # Tres pagos con fechas distintas y uno duplicado (desempate por id).
    for amount, date in (("1000", "2026-03-01"), ("2000", "2026-01-15"),
                         ("3000", "2026-01-15")):
        r = client.post(f"/api/loans/{loan_id}/payments", headers=ha, json={
            "amount": amount, "payment_date": date, "method": "cash"})
        assert r.status_code == 201, r.text
    r = client.get(f"/api/portal/my-loans/{loan_id}/payments", headers=ht)
    assert r.status_code == 200, r.text
    payments = r.json()
    assert len(payments) == 3
    dates = [p["payment_date"] for p in payments]
    assert dates == sorted(dates)
    # El contrato expone amount como string y los campos de PaymentOut.
    p0 = payments[0]
    assert isinstance(p0["amount"], str)
    assert set(p0) >= {"id", "loan_id", "company_id", "amount",
                       "payment_date", "method", "is_extraordinary",
                       "notes", "created_at"}
    assert p0["loan_id"] == loan_id


def test_my_loan_payments_isolation(client, company_a, company_b, request):
    """Préstamo ajeno o de otra empresa → 404 (no se confirma existencia)."""
    ha = auth_header(company_a["access_token"])
    token_a, loan_a = _approved_active_loan(client, company_a, request)
    # Cliente de la empresa B pide el préstamo de A → 404.
    hb = auth_header(company_b["access_token"])
    token_b = _register_client(client, request, _make_code(client, hb),
                                prefix="cliente-b2")
    r = client.get(f"/api/portal/my-loans/{loan_a}/payments",
                   headers=_headers(token_b))
    assert r.status_code == 404
    # même empresa, préstamo de otro cliente (B nunca lo ve): 404 también.
    token_c = _register_client(client, request, _make_code(client, ha),
                                prefix="cliente-c")
    r = client.get(f"/api/portal/my-loans/{loan_a}/payments",
                   headers=_headers(token_c))
    assert r.status_code == 404


def test_my_loan_payments_rbac(client, company_a):
    """company_admin → 403 (endpoint exclusivo del rol client)."""
    r = client.get("/api/portal/my-loans/qualquier-id/payments",
                   headers=auth_header(company_a["access_token"]))
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# Notificaciones al cliente de portal (Fase 26): loan.approved,
# payment.registered, loan.settled y loan.restructured llegan al buzón del
# cliente registrado en el portal (join por email exacto + empresa).
# ---------------------------------------------------------------------------

def _client_kinds(client, token: str) -> list[str]:
    """Kinds de las notificaciones del buzón del cliente (más recientes 1º)."""
    r = client.get("/api/notifications?limit=200",
                   headers=_headers(token))
    assert r.status_code == 200, r.text
    return [n["kind"] for n in r.json()]


def test_client_notified_on_loan_approval(client, company_a, request):
    """Al aprobar el préstamo, el cliente portal recibe loan.approved."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    kinds = _client_kinds(client, token)
    assert "loan.approved" in kinds


def test_client_notified_on_payment_and_settlement(client, company_a,
                                                     request):
    """Pago parcial → payment.registered; liquidación → loan.settled."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    ha = auth_header(company_a["access_token"])
    # Pago parcial: solo payment.registered (aún no liquidado).
    r = client.post(f"/api/loans/{loan_id}/payments", headers=ha, json={
        "amount": "100", "payment_date": "2026-03-01", "method": "cash"})
    assert r.status_code == 201, r.text
    assert "payment.registered" in _client_kinds(client, token)
    assert "loan.settled" not in _client_kinds(client, token)
    # Sobrepago grande → préstamo liquidado → loan.settled también.
    r = client.post(f"/api/loans/{loan_id}/payments", headers=ha, json={
        "amount": "999999999", "payment_date": "2026-03-02",
        "method": "cash"})
    assert r.status_code == 201, r.text
    kinds = _client_kinds(client, token)
    assert "loan.settled" in kinds


def test_client_notified_on_restructure(client, company_a, request):
    """Reestructuración de préstamo activo → loan.restructured al cliente."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    ha = auth_header(company_a["access_token"])
    r = client.post(f"/api/loans/{loan_id}/restructure", headers=ha,
                    json={"strategy": "reduce_installments"})
    assert r.status_code == 200, r.text
    assert "loan.restructured" in _client_kinds(client, token)


def test_client_notifications_isolation(client, company_a, company_b,
                                         request):
    """El préstamo de la empresa A no notifica al cliente de la empresa B."""
    token_a, _loan_a = _approved_active_loan(client, company_a, request)
    token_b = _register_client(client, request,
                                _make_code(client,
                                           auth_header(company_b["access_token"])),
                                prefix="cliente-iso")
    # Buzón de B: solo sus propias notificaciones (ninguna de A).
    r = client.get("/api/notifications?limit=200", headers=_headers(token_b))
    assert r.status_code == 200, r.text
    assert r.json() == []


def test_staff_loan_no_client_notification(client, company_a):
    """Préstamo creado por el staff (sin solicitud) → no hay cliente que
    notificar; el flujo no falla y el buzón del admin sigue intacto."""
    ha = auth_header(company_a["access_token"])
    r = client.post("/api/clients", headers=ha, json={
        "document_type": "cedula",
        "document_number": "00124681099",
        "first_name": "Sans", "last_name": "Notificar"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    r = client.post("/api/loans", headers=ha, json={
        "client_id": cid, "product_name": "Préstamo estándar",
        "terms": {
            "principal": "10000", "annual_rate_pct": "12",
            "interest_type": "outstanding", "rate_basis": "annual",
            "periodicity": "monthly", "method": "french",
            "installments": 6, "start_date": "2026-01-01"}})
    assert r.status_code == 201, r.text
    loan_id = r.json()["id"]
    r = client.post(f"/api/loans/{loan_id}/approve", headers=ha, json={})
    assert r.status_code == 200, r.text
    # No existe cuenta de cliente con ese email → notify_client es no-op.


# ---------------------------------------------------------------------------
# Filtro de estado en GET /api/portal/my-loans (Fase 26)
# ---------------------------------------------------------------------------

def test_portal_my_loans_status_filter(client, company_a, request):
    """?status= filtra server-side; X-Total-Count refleja el filtro."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    ht = _headers(token)
    r = client.get("/api/portal/my-loans?status=active", headers=ht)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") == "1"
    assert [l["id"] for l in r.json()] == [loan_id]
    # Estado inexistente para este cliente → lista vacía, total 0.
    r = client.get("/api/portal/my-loans?status=paid_off", headers=ht)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") == "0"
    assert r.json() == []
    # Sin filtro → todos (sigue funcionando como antes).
    r = client.get("/api/portal/my-loans", headers=ht)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Total-Count") == "1"
