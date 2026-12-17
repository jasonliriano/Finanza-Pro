"""Fase 5: documentos informativos en PDF (certificado, recibo, carta de saldo).

Cubre:
- Staff (loan_read): GET certificate/receipt/balance-letter → 200, %PDF,
  content-type application/pdf, Content-Disposition attachment; el contenido
  (streams ASCII85+Flate decodificados) trae títulos y dinero formateado.
- RBAC: investor (sin loan_read) → 403 en endpoints de staff; company_admin
  (sin portal_read) → 403 en endpoints del portal.
- Aislamiento del portal: préstamo ajeno / cross-company → 404 (sin fuga de
  existencia); recibo cuyo pago no pertenece al préstamo → 404.
- Logo de empresa: con logo subido el PDF sigue siendo válido (degradación
  a "sin logo" si el archivo falta, vía logo_bytes_for).
- Auditoría: la generación de documentos de staff deja entrada de audit.
"""
from __future__ import annotations

import base64
import re
import zlib

from tests.conftest import auth_header, _unique_email
from tests.test_phase24 import _make_code, _portal_application, _register_client
from tests.test_phase25 import _JPEG, _PNG
from tests.test_phase26 import _approved_active_loan


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _pdf_text(pdf: bytes) -> str:
    """Decodifica los streams de contenido de reportlab (ASCII85+Flate).

    Los streams de imagen (logo) también van Flate pero sin ASCII85; se
    omiten silenciosamente. El texto resultante usa escapes octales para
    no-ASCII, así que las aserciones deben usar substrings ASCII.
    """
    parts = []
    for raw in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        try:
            data = zlib.decompress(base64.a85decode(
                raw.rstrip(b"\r\n"), adobe=True))
        except Exception:
            continue
        parts.append(data.decode("latin-1"))
    return "\n".join(parts)


def _assert_pdf_response(r) -> None:
    assert r.status_code == 200, r.text
    assert r.content[:5] == b"%PDF-", "debe ser un PDF válido"
    assert r.headers["content-type"] == "application/pdf"
    cd = r.headers.get("content-disposition", "")
    assert cd.startswith("attachment;"), cd


# ---------------------------------------------------------------------------
# Staff: certificado / recibo / carta de saldo
# ---------------------------------------------------------------------------

def test_staff_certificate_pdf(client, company_a, request):
    """Certificado del staff: PDF válido con título y dinero formateado."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    r = client.get(f"/api/loans/{loan_id}/certificate.pdf", headers=h)
    _assert_pdf_response(r)
    assert "certificado-" in r.headers["content-disposition"]
    text = _pdf_text(r.content)
    assert "CERTIFICADO" in text
    # La solicitud del portal pide 50000 → dinero con miles y 2 decimales.
    assert "50,000.00 DOP" in text


def test_staff_receipt_pdf(client, company_a, request):
    """Recibo de un pago registrado: PDF válido con importe del pago."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    r = client.post(f"/api/loans/{loan_id}/payments", headers=h, json={
        "amount": "10000", "payment_date": "2026-01-15",
        "method": "transfer"})
    assert r.status_code == 201, r.text
    payment_id = r.json()["id"]
    r = client.get(
        f"/api/loans/{loan_id}/payments/{payment_id}/receipt.pdf",
        headers=h)
    _assert_pdf_response(r)
    assert "recibo-" in r.headers["content-disposition"]
    text = _pdf_text(r.content)
    assert "RECIBO DE PAGO" in text
    assert "10,000.00 DOP" in text


def test_staff_receipt_wrong_loan_404(client, company_a, request):
    """El pago debe pertenecer al préstamo de la ruta; si no → 404."""
    _, loan_a = _approved_active_loan(client, company_a, request)
    _, loan_b = _approved_active_loan(client, company_a, request,
                                       prefix="cliente2")
    h = auth_header(company_a["access_token"])
    r = client.post(f"/api/loans/{loan_b}/payments", headers=h, json={
        "amount": "5000", "payment_date": "2026-01-15",
        "method": "cash"})
    assert r.status_code == 201, r.text
    payment_b = r.json()["id"]
    r = client.get(
        f"/api/loans/{loan_a}/payments/{payment_b}/receipt.pdf", headers=h)
    assert r.status_code == 404, r.text


def test_staff_balance_letter_pdf(client, company_a, request):
    """Carta de saldo: PDF válido con título y tabla de amortización."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    r = client.get(f"/api/loans/{loan_id}/balance-letter.pdf", headers=h)
    _assert_pdf_response(r)
    assert "carta-saldo-" in r.headers["content-disposition"]
    text = _pdf_text(r.content)
    assert "CARTA DE SALDO" in text


def test_staff_list_payments_endpoint(client, company_a, request):
    """Staff (loan_read) lista los pagos de un préstamo; vacío si no hay."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    r = client.get(f"/api/loans/{loan_id}/payments", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == []
    r = client.post(f"/api/loans/{loan_id}/payments", headers=h, json={
        "amount": "10000", "payment_date": "2026-01-15",
        "method": "transfer"})
    assert r.status_code == 201, r.text
    r = client.get(f"/api/loans/{loan_id}/payments", headers=h)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["loan_id"] == loan_id


def test_staff_pdf_audit_logged(client, company_a, request):
    """Cada documento de staff genera su entrada de auditoría."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    client.get(f"/api/loans/{loan_id}/certificate.pdf", headers=h)
    client.get(f"/api/loans/{loan_id}/balance-letter.pdf", headers=h)
    r = client.get("/api/audit/logs", headers=h,
                   params={"q": "loan.certificate_generated"})
    assert r.status_code == 200, r.text
    assert r.json(), "debe existir auditoría de certificado"
    r = client.get("/api/audit/logs", headers=h,
                   params={"q": "loan.balance_letter_generated"})
    assert r.status_code == 200, r.text
    assert r.json(), "debe existir auditoría de carta de saldo"


# ---------------------------------------------------------------------------
# RBAC
# ---------------------------------------------------------------------------

def test_staff_pdf_investor_403(client, company_a, request):
    """investor solo tiene investor_read → 403 en PDFs de staff."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    email = _unique_email("inversor", request)
    r = client.post("/api/users", headers=auth_header(
        company_a["access_token"]), json={
            "email": email, "password": "InversorSecreta1!",
            "full_name": "Inversor Uno", "role": "investor"})
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login", json={
        "email": email, "password": "InversorSecreta1!"})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    for path in (f"/api/loans/{loan_id}/certificate.pdf",
                 f"/api/loans/{loan_id}/balance-letter.pdf",
                 f"/api/loans/{loan_id}/payments"):
        r = client.get(path, headers=_headers(token))
        assert r.status_code == 403, (path, r.status_code)


def test_portal_pdf_company_admin_403(client, company_a, request):
    """company_admin no tiene portal_read → 403 en PDFs del portal."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    r = client.get(f"/api/portal/my-loans/{loan_id}/certificate.pdf",
                   headers=h)
    assert r.status_code == 403, r.text


# ---------------------------------------------------------------------------
# Portal: aislamiento de propiedad
# ---------------------------------------------------------------------------

def test_portal_pdf_client_own_loan(client, company_a, request):
    """El cliente ve los tres documentos de SU préstamo."""
    token, loan_id = _approved_active_loan(client, company_a, request)
    ht = _headers(token)
    r = client.get(f"/api/portal/my-loans/{loan_id}/certificate.pdf",
                   headers=ht)
    _assert_pdf_response(r)
    assert "CERTIFICADO" in _pdf_text(r.content)
    r = client.get(f"/api/portal/my-loans/{loan_id}/balance-letter.pdf",
                   headers=ht)
    _assert_pdf_response(r)
    assert "CARTA DE SALDO" in _pdf_text(r.content)


def test_portal_pdf_foreign_404(client, company_a, request):
    """Otro cliente de la misma empresa no ve el préstamo ajeno → 404."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    code = _make_code(client, auth_header(company_a["access_token"]))
    other = _register_client(client, request, code, prefix="ajeno")
    for path in (f"/api/portal/my-loans/{loan_id}/certificate.pdf",
                 f"/api/portal/my-loans/{loan_id}/balance-letter.pdf"):
        r = client.get(path, headers=_headers(other))
        assert r.status_code == 404, (path, r.status_code)


def test_portal_pdf_cross_company_404(client, company_a, company_b,
                                       request):
    """Cliente de otra empresa nunca alcanza el préstamo → 404."""
    _, loan_a = _approved_active_loan(client, company_a, request)
    token_b, _ = _approved_active_loan(client, company_b, request,
                                        prefix="clienteb")
    r = client.get(f"/api/portal/my-loans/{loan_a}/certificate.pdf",
                   headers=_headers(token_b))
    assert r.status_code == 404, r.text


def test_portal_receipt_wrong_loan_404(client, company_a, request):
    """Pago de otro préstamo → 404 también desde el portal."""
    _, loan_a = _approved_active_loan(client, company_a, request)
    _, loan_b = _approved_active_loan(client, company_a, request,
                                       prefix="cliente2")
    h = auth_header(company_a["access_token"])
    r = client.post(f"/api/loans/{loan_b}/payments", headers=h, json={
        "amount": "5000", "payment_date": "2026-01-15",
        "method": "cash"})
    assert r.status_code == 201, r.text
    payment_b = r.json()["id"]
    # El cliente de loan_a intenta pedir el recibo de loan_b.
    code = _make_code(client, h)
    cliente_a = _register_client(client, request, code, prefix="propietario")
    r = client.get(
        f"/api/portal/my-loans/{loan_a}/payments/{payment_b}/receipt.pdf",
        headers=_headers(cliente_a))
    assert r.status_code == 404, r.text


# ---------------------------------------------------------------------------
# Logo de empresa en los PDFs
# ---------------------------------------------------------------------------

def test_pdf_with_company_logo(client, company_a, request):
    """Con logo subido, el certificado sigue siendo un PDF válido."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    r = client.post("/api/company/logo", headers=h,
                    files={"file": ("logo.png", _PNG, "image/png")})
    assert r.status_code in (200, 201), r.text
    r = client.get(f"/api/loans/{loan_id}/certificate.pdf", headers=h)
    _assert_pdf_response(r)
    assert "CERTIFICADO" in _pdf_text(r.content)


def test_pdf_without_logo_still_valid(client, company_a, request):
    """Sin logo (degradación) el documento se genera igual."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    r = client.get(f"/api/loans/{loan_id}/certificate.pdf", headers=h)
    _assert_pdf_response(r)


def test_logo_jpeg_accepted_for_pdf(client, company_a, request):
    """El logo JPEG también se acepta y no rompe el PDF."""
    _, loan_id = _approved_active_loan(client, company_a, request)
    h = auth_header(company_a["access_token"])
    r = client.post("/api/company/logo", headers=h,
                    files={"file": ("logo.jpg", _JPEG, "image/jpeg")})
    assert r.status_code in (200, 201), r.text
    r = client.get(f"/api/loans/{loan_id}/balance-letter.pdf", headers=h)
    _assert_pdf_response(r)
    assert "CARTA DE SALDO" in _pdf_text(r.content)