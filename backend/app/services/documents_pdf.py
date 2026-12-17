"""Documentos informativos de marca en PDF (Fase 5).

Tres documentos generados con reportlab, modelados sobre ``contract_pdf``:

- ``build_certificate_pdf``: certificado de préstamo — snapshot de
  condiciones + estado vivo del motor (saldo, pagado, mora).
- ``build_receipt_pdf``: recibo de un pago individual con contexto del
  préstamo y del cliente.
- ``build_balance_letter_pdf``: carta de saldo — situación de cuenta actual
  + tabla de amortización completa.

Son documentos INFORMATIVOS: no tienen valor fiscal (no generan NCF; esa
complejidad vive fuera de este alcance). El dinero se formatea con
separadores de miles y 2 decimales como string, nunca floats.

El logo de empresa se pasa ya resuelto como ``logo_bytes`` (None si no
hay); WebP se convierte a PNG vía Pillow porque reportlab no lo soporta
de forma nativa. Cualquier fallo al procesar el logo degrada a "sin logo"
en vez de romper el documento.
"""
from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Sequence

from app.engine import terms_from_dict
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

_PRIMARY = colors.HexColor("#10243A")
_ACCENT = colors.HexColor("#2563EB")

# Estados del préstamo: el motor usa MAYÚSCULAS (ACTIVE|OVERDUE|PAID_OFF|
# DUNNING) y la columna persistida minúsculas (pending|active|overdue|
# paid_off). El mapa cubre ambos casos (paridad con ENUM_LABELS de ui.tsx).
_STATUS_LABELS = {
    "pending": "Pendiente",
    "active": "Activo",
    "overdue": "En mora",
    "paid_off": "Pagado",
    "PENDING": "Pendiente",
    "ACTIVE": "Activo",
    "OVERDUE": "En mora",
    "PAID_OFF": "Pagado",
    "DUNNING": "En gestión de cobro",
}

_INTEREST_LABELS = {
    "flat_init": "Interés fijo sobre capital inicial",
    "outstanding": "Interés sobre saldo insoluto",
    "simple_init": "Interés simple sobre capital inicial",
    "compound": "Interés compuesto",
}

_METHOD_LABELS = {
    "french": "Francés (cuota fija)",
    "german": "Alemán (amortización constante)",
    "flat_interest_at_maturity": "Interés flat al vencimiento",
    "bullet": "Bullet (balloon)",
    "custom": "Personalizado",
}

# Métodos de pago registrados (LoanPayment.method): valores minúsculos.
_PAYMENT_METHOD_LABELS = {
    "cash": "Efectivo",
    "transfer": "Transferencia",
    "check": "Cheque",
    "card": "Tarjeta",
    "savings": "Ahorros",
}

_DOC_LABELS = {"cedula": "Cédula", "rnc": "RNC", "pasaporte": "Pasaporte"}


def _fmt_money(value: Decimal, currency: str) -> str:
    """1234567.8 → '1,234,567.80 DOP'."""
    q = Decimal(value).quantize(Decimal("0.01"))
    return f"{q:,.2f} {currency}"


def _fmt_rate(value: Decimal) -> str:
    return f"{Decimal(value):.6f}".rstrip("0").rstrip(".") + " %"


def _styles() -> dict:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("title", parent=base["Title"], fontSize=16,
                                textColor=_PRIMARY, spaceAfter=6),
        "h2": ParagraphStyle("h2", parent=base["Heading2"], fontSize=12,
                             textColor=_PRIMARY, spaceBefore=10, spaceAfter=4),
        "body": ParagraphStyle("body", parent=base["BodyText"], fontSize=9.5,
                               leading=13),
        "small": ParagraphStyle("small", parent=base["BodyText"], fontSize=8,
                                textColor=colors.HexColor("#64748B")),
    }


def _logo_image(logo_bytes: bytes | None):
    """Flowable Image del logo, o None si no hay logo / no se puede decodificar.

    reportlab soporta PNG/JPEG de forma nativa; un WebP (o cualquier otro
    formato no nativo) se reconvierte a PNG vía Pillow. Máximo 4 cm de
    ancho × 2 cm de alto respetando la proporción.
    """
    if not logo_bytes:
        return None
    try:
        from PIL import Image as PILImage
        img = PILImage.open(io.BytesIO(logo_bytes))
        img.load()  # fuerza el descodificado real: bytes inválidos → excepción
        if img.format not in ("PNG", "JPEG"):
            buf = io.BytesIO()
            img.convert("RGB" if img.mode not in ("RGB", "RGBA") else img.mode
                        ).save(buf, format="PNG")
            data = buf.getvalue()
        else:
            data = logo_bytes
        w, h = img.size
        if w <= 0 or h <= 0:
            return None
    except Exception:
        return None  # degrada a "sin logo" sin romper el documento
    max_w, max_h = 4 * cm, 2 * cm
    scale = min(max_w / w, max_h / h)
    return Image(io.BytesIO(data), width=w * scale, height=h * scale)


def _brand_header(company, logo_bytes: bytes | None) -> list:
    """Encabezado de marca: logo (opcional) + nombre y datos de contacto.

    Todos los campos de contacto son opcionales (empresas legacy sin
    perfil completo): se omiten en vez de imprimir "None"/vacío.
    """
    st = _styles()
    flowables: list = []
    name = getattr(company, "name", None) or "Finanza Pro"
    contact_bits: list[str] = []
    if getattr(company, "rnc", None):
        contact_bits.append(f"RNC: {company.rnc}")
    if getattr(company, "phone", None):
        contact_bits.append(f"Tel: {company.phone}")
    if getattr(company, "address", None):
        contact_bits.append(f"Dirección: {company.address}")
    if getattr(company, "email", None):
        contact_bits.append(company.email)
    if getattr(company, "website", None):
        contact_bits.append(str(company.website))

    logo = _logo_image(logo_bytes)
    if logo is not None:
        info = [Paragraph(f"<b>{name}</b>", st["title"])]
        if contact_bits:
            info.append(Paragraph(" · ".join(contact_bits), st["small"]))
        info_tbl = Table([[logo, info]], colWidths=[4.2 * cm, 12.3 * cm])
        info_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        flowables.append(info_tbl)
    else:
        flowables.append(Paragraph(f"<b>{name}</b>", st["title"]))
        if contact_bits:
            flowables.append(Paragraph(" · ".join(contact_bits), st["small"]))
    flowables.append(Spacer(1, 0.15 * cm))
    # Filete de acento bajo el encabezado.
    rule = Table([[""]], colWidths=[16.5 * cm], rowHeights=[1.2])
    rule.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), _ACCENT),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    flowables.append(rule)
    flowables.append(Spacer(1, 0.35 * cm))
    return flowables


def _kv_table(rows: Sequence[tuple[str, str]]) -> Table:
    st = _styles()
    data = [[Paragraph(f"<b>{k}</b>", st["body"]), Paragraph(v, st["body"])]
            for k, v in rows]
    t = Table(data, colWidths=[5.5 * cm, 11 * cm])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
    return t


def _data_table(data: list, col_widths, *, align_right_from: int | None = None,
                ) -> Table:
    """Tabla de datos con cabecera navy sobre papel y bordes suaves."""
    t = Table(data, colWidths=col_widths, repeatRows=1)
    style = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F7FA")),
        ("TEXTCOLOR", (0, 0), (-1, 0), _PRIMARY),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#F8FAFC")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    if align_right_from is not None:
        style.append(("ALIGN", (align_right_from, 1), (-1, -1), "RIGHT"))
    t.setStyle(TableStyle(style))
    return t


def _schedule_table(lines, currency: str) -> Table:
    header = ["#", "Vencimiento", "Cuota", "Interés", "Capital", "Saldo"]
    data = [header]
    for ln in lines:
        data.append([
            str(ln.number),
            ln.due_date.isoformat(),
            _fmt_money(ln.total_payment, currency),
            _fmt_money(ln.interest, currency),
            _fmt_money(ln.principal, currency),
            _fmt_money(ln.ending_balance, currency),
        ])
    return _data_table(data,
                       [1 * cm, 2.6 * cm, 3.4 * cm, 3.4 * cm, 3.4 * cm,
                        3.4 * cm],
                       align_right_from=2)


def _client_rows(client) -> list[tuple[str, str]]:
    doc_label = _DOC_LABELS.get(
        getattr(client, "document_type", "") or "", "Documento")
    rows = [
        ("Titular", str(getattr(client, "full_name", "") or "—")),
        (f"{doc_label} N.º", str(getattr(client, "document_number", "") or "—")),
    ]
    if getattr(client, "phone", None):
        rows.append(("Teléfono", str(client.phone)))
    if getattr(client, "email", None):
        rows.append(("Email", str(client.email)))
    return rows


def _conditions_rows(terms, currency: str, product_name: str) -> list:
    return [
        ("Producto", str(product_name)),
        ("Monto principal", _fmt_money(terms.principal, currency)),
        ("Tasa de interés", _fmt_rate(terms.annual_rate_pct)),
        ("Tipo de interés", _INTEREST_LABELS.get(
            terms.interest_type.value, terms.interest_type.value)),
        ("Base de tasa", terms.rate_basis.value),
        ("Periodicidad", terms.periodicity.value),
        ("Sistema de amortización", _METHOD_LABELS.get(
            terms.method.value, terms.method.value)),
        ("Número de cuotas", str(terms.installments)),
        ("Periodos de gracia", str(terms.grace_periods)),
        ("Gracia de mora (días)", str(terms.grace_days)),
        ("Tasa diaria de mora",
         _fmt_rate(terms.late_fee_daily_rate_pct)
         if Decimal(terms.late_fee_daily_rate_pct) else "Sin mora proporcional"),
        ("Estrategia de redondeo", terms.round_strategy.value),
    ]


def _build(buf: BytesIO, doc_kwargs: dict, story: list) -> bytes:
    doc = SimpleDocTemplate(
        buf, pagesize=LETTER,
        leftMargin=2 * cm, rightMargin=2 * cm,
        topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        **doc_kwargs,
    )
    doc.build(story)
    return buf.getvalue()


def build_certificate_pdf(*, company, client, loan, view,
                          logo_bytes: bytes | None = None) -> bytes:
    """Certificado de préstamo: condiciones + estado vivo del motor."""
    st = _styles()
    terms = terms_from_dict(loan.terms_snapshot)
    currency = str(loan.terms_snapshot.get("currency", "DOP"))
    schedule_lines = view.schedule.lines
    first_unpaid = next(
        (l for l in schedule_lines if l.status.value != "PAID"), None)

    buf = BytesIO()
    story: list = []
    story += _brand_header(company, logo_bytes)
    story.append(Paragraph("CERTIFICADO DE PRÉSTAMO", st["title"]))
    story.append(Paragraph(
        f"Emisión: {date.today().isoformat()} · Identificador: {loan.id}",
        st["small"]))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph("1. DATOS DEL TITULAR", st["h2"]))
    story.append(_kv_table(_client_rows(client)))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph("2. CONDICIONES FINANCIERAS", st["h2"]))
    story.append(_kv_table(
        _conditions_rows(terms, currency, loan.product_name)))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph("3. ESTADO ACTUAL", st["h2"]))
    story.append(Paragraph(
        "Situación de cuenta derivada del motor financiero a fecha de emisión:",
        st["body"]))
    story.append(Spacer(1, 0.15 * cm))
    status_rows = [
        ("Estado", _STATUS_LABELS.get(view.status, view.status)),
        ("Saldo actual (capital vivo)",
         _fmt_money(view.current_balance, currency)),
        ("Total pagado", _fmt_money(view.total_paid, currency)),
        ("Mora", _fmt_money(view.overdue_amount, currency)),
        ("Máximo días en mora", str(view.max_days_overdue)),
        ("Cuotas pagadas", f"{view.paid_lines} de {len(schedule_lines)}"),
        ("Próximo vencimiento",
         first_unpaid.due_date.isoformat() if first_unpaid else "—"),
    ]
    story.append(_kv_table(status_rows))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph("4. TABLA DE AMORTIZACIÓN", st["h2"]))
    story.append(_schedule_table(schedule_lines, currency))
    story.append(Spacer(1, 0.4 * cm))
    story.append(Paragraph(
        "Documento informativo generado electrónicamente por FINANZA PRO. El "
        "estado de cuenta refleja los pagos registrados hasta la fecha de "
        "emisión; las condiciones corresponden al snapshot del préstamo.",
        st["small"]))
    return _build(buf, {"title": f"Certificado de préstamo {loan.id}",
                         "author": str(getattr(company, "name", "") or "")},
                  story)


def build_receipt_pdf(*, company, client, loan, payment,
                      logo_bytes: bytes | None = None) -> bytes:
    """Recibo de un pago individual; contexto estable del préstamo/cliente."""
    st = _styles()
    terms = terms_from_dict(loan.terms_snapshot)
    currency = str(loan.terms_snapshot.get("currency", "DOP"))

    buf = BytesIO()
    story: list = []
    story += _brand_header(company, logo_bytes)
    story.append(Paragraph("RECIBO DE PAGO", st["title"]))
    story.append(Paragraph(
        f"Emisión: {date.today().isoformat()}", st["small"]))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph("1. PAGO RECIBIDO", st["h2"]))
    method = str(payment.method or "")
    receipt_rows = [
        ("Recibo N.º", str(payment.id)),
        ("Fecha del pago", payment.payment_date.isoformat()
         if payment.payment_date else "—"),
        ("Método de pago",
         _PAYMENT_METHOD_LABELS.get(method, method or "—")),
        ("Monto", f"<b>{_fmt_money(payment.amount, currency)}</b>"),
        ("Extraordinario", "Sí" if payment.is_extraordinary else "No"),
    ]
    if payment.notes:
        receipt_rows.append(("Notas", str(payment.notes)))
    story.append(_kv_table(receipt_rows))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph("2. PRÉSTAMO ASOCIADO", st["h2"]))
    doc_label = _DOC_LABELS.get(
        getattr(client, "document_type", "") or "", "Documento")
    loan_rows = [
        ("Préstamo N.º", str(loan.id)),
        ("Producto", str(loan.product_name)),
        ("Titular", f"{client.full_name}"
                    f" — {doc_label} N.º: {client.document_number}"),
        ("Monto principal", _fmt_money(terms.principal, currency)),
        ("Cuotas del préstamo", str(terms.installments)),
    ]
    story.append(_kv_table(loan_rows))
    story.append(Spacer(1, 0.4 * cm))
    story.append(Paragraph(
        "Este recibo acredita la recepción del pago descrito y se emite como "
        "comprobante informativo; no constituye comprobante fiscal. "
        "Generado electrónicamente por FINANZA PRO.",
        st["small"]))
    return _build(buf, {"title": f"Recibo de pago {payment.id}",
                         "author": str(getattr(company, "name", "") or "")},
                  story)


def build_balance_letter_pdf(*, company, client, loan, view,
                              logo_bytes: bytes | None = None) -> bytes:
    """Carta de saldo: situación de cuenta actual + tabla completa."""
    st = _styles()
    currency = str(loan.terms_snapshot.get("currency", "DOP"))
    schedule_lines = view.schedule.lines
    first_unpaid = next(
        (l for l in schedule_lines if l.status.value != "PAID"), None)

    buf = BytesIO()
    story: list = []
    story += _brand_header(company, logo_bytes)
    story.append(Paragraph("CARTA DE SALDO", st["title"]))
    story.append(Paragraph(
        f"Fecha: {date.today().isoformat()} · Préstamo N.º: {loan.id}",
        st["small"]))
    story.append(Spacer(1, 0.3 * cm))

    doc_label = _DOC_LABELS.get(
        getattr(client, "document_type", "") or "", "Documento")
    company_line = str(getattr(company, "name", "") or "")
    rnc_line = (f", RNC {company.rnc}"
                if getattr(company, "rnc", None) else "")
    story.append(Paragraph(
        f"Por medio de la presente, <b>{company_line}{rnc_line}</b> certifica "
        f"que <b>{client.full_name}</b>, identificado(a) con "
        f"{doc_label} N.º {client.document_number}, mantiene con esta entidad "
        f"el préstamo N.º <b>{loan.id}</b>, el cual a fecha de hoy presenta la "
        f"siguiente situación de cuenta:", st["body"]))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph("SITUACIÓN DE CUENTA", st["h2"]))
    balance_rows = [
        ("Estado", _STATUS_LABELS.get(view.status, view.status)),
        ("Saldo actual (capital vivo)",
         _fmt_money(view.current_balance, currency)),
        ("Interés pendiente", _fmt_money(view.unpaid_interest, currency)),
        ("Capital pendiente", _fmt_money(view.unpaid_principal, currency)),
        ("Mora", _fmt_money(view.overdue_amount, currency)),
        ("Máximo días en mora", str(view.max_days_overdue)),
        ("Total pagado", _fmt_money(view.total_paid, currency)),
        ("Crédito no aplicado", _fmt_money(view.unapplied_credit, currency)),
        ("Próximo vencimiento",
         first_unpaid.due_date.isoformat() if first_unpaid else "—"),
    ]
    story.append(_kv_table(balance_rows))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph("TABLA DE AMORTIZACIÓN", st["h2"]))
    story.append(_schedule_table(schedule_lines, currency))
    story.append(Spacer(1, 0.4 * cm))
    story.append(Paragraph(
        "Documento informativo emitido automáticamente; el saldo refleja los "
        "pagos registrados hasta la fecha de emisión. Generado electrónicamente "
        "por FINANZA PRO.", st["small"]))
    return _build(buf, {"title": f"Carta de saldo {loan.id}",
                         "author": str(getattr(company, "name", "") or "")},
                  story)