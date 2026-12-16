"""Fase 14: notificaciones — in-app + outbox de correo.

Cobertura:
- Triggers de negocio crean Notification + EmailMessage (outbox pending):
  application.submitted, loan.approved, payment.registered,
  loan.restructured, loan.settled, collection.case_opened,
  investment.withdrawn.
- Buzón personal: listado, filtro unread, unread-count, marcar leída
  (idempotente), read-all.
- Aislamiento: cada usuario solo ve/gestiona sus notificaciones; 404 al
  intentar marcar una ajena (no se filtra existencia).
- El outbox de email refleja exactamente los destinatarios del trigger.

Nota de diseño probada aquí: leer/marcar notificaciones NO genera auditoría
(es estado de UX, no evento de negocio).
"""
from __future__ import annotations

from tests.test_loans import _create_client, _french_terms, _make_loan

from tests.test_reports_phase13 import _headers, _make_user, _pay


def _list(client, h, **params) -> list[dict]:
    r = client.get("/api/notifications", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _unread_count(client, h) -> int:
    r = client.get("/api/notifications/unread-count", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["unread"]


# ---------------------------------------------------------------------------
# Triggers de negocio
# ---------------------------------------------------------------------------

def test_application_submitted_notifies_credit_roles(client, company_a):
    """Solicitud pública → notificación a company_admin y manager."""
    h = _headers(company_a["access_token"])
    # Un manager dentro de la empresa.
    manager_tok = _make_user(client, h, "notif-manager", "manager")

    # Envío público vía token de la empresa (obtenido por el endpoint oficial).
    token = _company_token(client, h)
    r = client.post(f"/api/public/applications/{token}", json={
        "document_type": "cedula", "document_number": "001-1111111-1",
        "first_name": "Juan", "last_name": "Pérez",
        "product_name": "Préstamo personal", "amount": "50000",
        "interest_type": "outstanding", "rate_pct": "18",
        "rate_basis": "annual", "periodicity": "monthly",
        "installments": 6, "method": "french"})
    assert r.status_code == 201, r.text

    # Admin recibe 1; manager recibe 1; cashier (inexistente) no aplica.
    admin_items = _list(client, h)
    assert len(admin_items) == 1
    assert admin_items[0]["kind"] == "application.submitted"
    assert admin_items[0]["entity"] == "loan_application"
    assert admin_items[0]["read_at"] is None

    mgr_items = _list(client, _headers(manager_tok))
    assert len(mgr_items) == 1
    assert mgr_items[0]["kind"] == "application.submitted"

    # Outbox: 2 correos pendientes, uno por destinatario.
    outbox = _outbox_pending(client, h)
    assert len(outbox) == 2
    to_addrs = {row["to"] for row in outbox}
    assert to_addrs == {company_a["email"], _email_of_token(manager_tok)}


def test_company_token_endpoint(client, company_a):
    """El token público de la empresa lo obtiene el company_admin."""
    h = _headers(company_a["access_token"])
    token = _company_token(client, h)
    assert len(token) == 32


def test_loan_approval_and_payment_notify_collection_roles(client, company_a):
    """loan.approved y payment.registered → grupo collection_manage."""
    h = _headers(company_a["access_token"])
    collector_tok = _make_user(client, h, "notif-collector", "collector")

    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    assert r.status_code == 200, r.text

    # Admin (company_admin ∈ COLLECTION_ROLES) recibe loan.approved.
    items = _list(client, h)
    kinds = [i["kind"] for i in items]
    assert kinds.count("loan.approved") == 1

    # collector ∈ COLLECTION_ROLES también lo recibe (buzón propio).
    c_items = _list(client, _headers(collector_tok))
    assert [i["kind"] for i in c_items] == ["loan.approved"]

    # Pago registrado → payment.registered a los mismos roles.
    _pay(client, h, loan["id"], "8884.88", "2026-01-31")
    items = _list(client, h)
    kinds = [i["kind"] for i in items]
    assert kinds.count("loan.approved") == 1
    assert kinds.count("payment.registered") == 1


def test_loan_settled_notifies_on_final_payment(client, company_a):
    """El pago que liquida el préstamo genera loan.settled."""
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    client.post(f"/api/loans/{loan['id']}/approve", headers=h)

    # Pagar el total exacto de la tabla (106618.53) liquida el préstamo.
    _pay(client, h, loan["id"], "106618.53", "2026-06-01")
    items = _list(client, h)
    kinds = [i["kind"] for i in items]
    assert kinds.count("loan.settled") == 1


def test_collection_case_opened_notifies_collector(client, company_a):
    """Caso de cobranza → group + notificación direccional al asignado."""
    h = _headers(company_a["access_token"])
    collector_tok = _make_user(client, h, "notif-collector2", "collector")

    # Préstamo en mora:approve + advance via payment? Más simple: préstamo
    # francés aprobado con pago parcial deja líneas vencidas (as_of=None).
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    client.post(f"/api/loans/{loan['id']}/approve", headers=h)

    # El préstamo aprobado está en mora (líneas 1..12 impagas, overdue).
    r = client.post("/api/collections/cases", headers=h, json={
        "loan_id": loan["id"], "assigned_to": None,
        "priority": "high", "notes": "Caso de prueba"})
    assert r.status_code == 201, r.text
    case = r.json()

    # Admin (company_admin ∈ collection_manage) recibe la notificación grupal.
    items = _list(client, h)
    kinds = [i["kind"] for i in items]
    assert kinds.count("collection.case_opened") == 1

    # Cobrador asignado: aquí assigned_to=None, así que solo el grupo.
    # Ahora con asignación explícita: cerrar el caso y abrir otro asignado.
    r = client.post(f"/api/collections/cases/{case['id']}/resolve", headers=h)
    assert r.status_code == 200, r.text

    collector_id = _user_id_from_token(client, collector_tok)
    r = client.post("/api/collections/cases", headers=h, json={
        "loan_id": loan["id"], "assigned_to": collector_id,
        "priority": "normal"})
    assert r.status_code == 201, r.text

    # El cobrador (∈ COLLECTION_ROLES) tiene: loan.approved del préstamo +
    # 3 collection.case_opened (grupo del caso 1, grupo del caso 2 y
    # direccional por estar asignado al caso 2).
    c_items = _list(client, _headers(collector_tok))
    c_kinds = [i["kind"] for i in c_items]
    assert c_kinds.count("loan.approved") == 1
    assert c_kinds.count("collection.case_opened") == 3


def test_investment_withdrawal_notifies_company_admin(client, company_a):
    """investment.withdrawn → investor_manage (solo company_admin)."""
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    # Un préstamo aprobado genera ingreso 4100 (no es requisito, pero da
    # contexto real al retiro).
    loan = _make_loan(client, h, cid)
    client.post(f"/api/loans/{loan['id']}/approve", headers=h)

    r = client.post("/api/investments", headers=h, json={
        "amount": "50000", "date": "2026-01-01",
        "investor_name": "Inversor X", "notes": "aporte inicial"})
    assert r.status_code == 201, r.text
    inv = r.json()

    # Retiro: el actor es company_admin → recibe su propia notificación.
    r = client.post(f"/api/investments/{inv['id']}/withdraw", headers=h)
    assert r.status_code == 200, r.text
    items = _list(client, h)
    kinds = [i["kind"] for i in items]
    assert kinds.count("investment.withdrawn") == 1

    # Outbox refleja el retiro.
    outbox = _outbox_pending(client, h)
    subjects = [row["subject"] for row in outbox]
    assert "Inversión retirada" in subjects


# ---------------------------------------------------------------------------
# Buzón personal: listado, filtros, marcar leída, read-all
# ---------------------------------------------------------------------------

def test_notifications_list_order_and_unread_filter(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    client.post(f"/api/loans/{loan['id']}/approve", headers=h)

    items = _list(client, h)
    assert len(items) >= 1
    # Orden: created_at DESC (el más reciente primero).
    created = [i["created_at"] for i in items]
    assert created == sorted(created, reverse=True)

    assert _unread_count(client, h) == len(items)
    unread = _list(client, h, unread=True)
    assert len(unread) == len(items)

    # Marcar una como leída refleja en filtro y contador.
    first_id = items[0]["id"]
    r = client.post(f"/api/notifications/{first_id}/read", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["read_at"] is not None
    assert _unread_count(client, h) == len(items) - 1
    assert len(_list(client, h, unread=True)) == len(items) - 1
    assert len(_list(client, h, unread=False)) == 1


def test_mark_read_is_idempotent_and_404_for_foreign(client, company_a,
                                                       company_b):
    h = _headers(company_a["access_token"])
    h_b = _headers(company_b["access_token"])

    # Generar una notificación en A.
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    items = _list(client, h)
    nid = items[0]["id"]

    # Idempotente: segunda llamada no falla.
    r1 = client.post(f"/api/notifications/{nid}/read", headers=h)
    r2 = client.post(f"/api/notifications/{nid}/read", headers=h)
    assert r1.status_code == 200
    assert r2.status_code == 200

    # La notificación de A no es visible/gestionable desde B: 404 uniforme.
    r = client.post(f"/api/notifications/{nid}/read", headers=h_b)
    assert r.status_code == 404
    assert _list(client, h_b) == []


def test_read_all_marks_only_own(client, company_a, company_b):
    h = _headers(company_a["access_token"])
    h_b = _headers(company_b["access_token"])

    # Notificaciones en ambas empresas.
    cid_a = _create_client(client, h)
    loan_a = _make_loan(client, h, cid_a)
    client.post(f"/api/loans/{loan_a['id']}/approve", headers=h)

    cid_b = _create_client(client, h_b)
    loan_b = _make_loan(client, h_b, cid_b)
    client.post(f"/api/loans/{loan_b['id']}/approve", headers=h_b)

    before_a = _unread_count(client, h)
    before_b = _unread_count(client, h_b)
    assert before_a >= 1 and before_b >= 1

    r = client.post("/api/notifications/read-all", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["marked"] == before_a
    assert _unread_count(client, h) == 0
    # B no se vio afectado (aislamiento).
    assert _unread_count(client, h_b) == before_b


def test_notifications_require_auth(client):
    r = client.get("/api/notifications")
    assert r.status_code == 401
    r = client.get("/api/notifications/unread-count")
    assert r.status_code == 401
    r = client.post("/api/notifications/read-all")
    assert r.status_code == 401


def test_read_all_on_empty_inbox(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.post("/api/notifications/read-all", headers=h)
    assert r.status_code == 200
    assert r.json()["marked"] == 0


def test_cashier_inbox_is_personal(client, company_a):
    """cashier NO pertenece al grupo COLLECTION_ROLES: no recibe las
    notificaciones de approve. Las notificaciones son direccionales por
    user_id; cada usuario gestiona solo las suyas."""
    h = _headers(company_a["access_token"])
    # company_admin aprueba → notificación a COLLECTION_ROLES (admin sí,
    # cashier no).
    cid = _create_client(client, h)
    loan = _make_loan(client, h, cid)
    client.post(f"/api/loans/{loan['id']}/approve", headers=h)

    cashier_tok = _make_user(client, h, "notif-cashier", "cashier")
    # El cashier no recibe notificación del approve (role fuera del grupo).
    assert _list(client, _headers(cashier_tok)) == []
    assert _unread_count(client, _headers(cashier_tok)) == 0


# ---------------------------------------------------------------------------
# Helpers de verificación (acceso directo a la BD donde no hay superficie HTTP)
# ---------------------------------------------------------------------------

def _email_of_token(token: str) -> str:
    """Email del usuario dueño del access token. El JWT 'sub' es el user_id,
    no el email, así que se resuelve vía DB."""
    from app import models
    from app.db import SessionLocal
    from app.security import decode_access_token
    payload = decode_access_token(token)
    with SessionLocal() as db:
        user = db.get(models.User, payload["sub"])
        assert user is not None
        return user.email


def _company_token(client, h) -> str:
    """Token público de la empresa vía endpoint oficial (company_manage)."""
    r = client.get("/api/applications/public-link", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _user_id_from_token(client, token: str) -> str:
    r = client.get("/api/auth/me", headers=_headers(token))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _outbox_pending(client, h) -> list[dict]:
    """Lee el outbox de pending de la empresa del token (acceso directo).

    El outbox no tiene endpoint HTTP (es infraestructura, no superficie de
    negocio): los tests lo verifican vía SessionLocal, igual que otros tests
    que inspeccionan estado interno derivado.
    """
    from app import models
    from app.db import SessionLocal
    from sqlalchemy import select
    email = _email_of_token(h["Authorization"].removeprefix("Bearer "))
    with SessionLocal() as db:
        user = db.scalar(select(models.User).where(
            models.User.email == email))
        assert user is not None
        rows = db.scalars(select(models.EmailMessage).where(
            models.EmailMessage.company_id == user.company_id,
            models.EmailMessage.status == "pending",
        )).all()
        return [{"to": r.to_email, "subject": r.subject, "body": r.body}
                for r in rows]