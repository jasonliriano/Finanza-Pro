"""Generación de contratos de préstamo en PDF (Fase 10).

El contrato se genera desde el snapshot de condiciones firmado
(``loan.terms_snapshot``) y la tabla de amortización teórica del motor.
No incluye estado de pagos: es un documento contractual, no un estado de
cuenta. Money se formatea con separadores de miles y 2 decimales.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Iterable, Sequence

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from app.engine import build_schedule, terms_from_dict

_PRIMARY = colors.HexColor("#10243A")
_ACCENT = colors.HexColor("#2563EB")

_TYPE_LABELS = {
    "vehiculo": "Vehículo",
    "inmueble": "Inmueble",
    "nomina": "Deducción por nómina",
    "pagare": "Pagaré",
    "aval_personal": "Aval personal",
    "otro": "Otro",
}

_INTEREST_LABELS = {
    "FLAT_INIT": "Interés fijo sobre capital inicial",
    "OUTSTANDING": "Interés sobre saldo insoluto",
    "SIMPLE_INIT": "Interés simple sobre capital inicial",
    "COMPOUND": "Interés compuesto",
}

_METHOD_LABELS = {
    "FRENCH": "Francés (cuota fija)",
    "GERMAN": "Alemán (amortización constante)",
    "FLAT_INTEREST_AT_MATURITY": "Interés flat al vencimiento",
    "BULLET": "Bullet (balloon)",
    "CUSTOM": "Personalizado",
}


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


def _kv_table(rows: Sequence[tuple[str, str]]) -> Table:
    data = [[Paragraph(f"<b>{k}</b>", _styles()["body"]),
             Paragraph(v, _styles()["body"])] for k, v in rows]
    t = Table(data, colWidths=[5.5 * cm, 11 * cm])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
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
    t = Table(data, colWidths=[1 * cm, 2.6 * cm, 3.4 * cm, 3.4 * cm,
                               3.4 * cm, 3.4 * cm], repeatRows=1)
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F7FA")),
        ("TEXTCOLOR", (0, 0), (-1, 0), _PRIMARY),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return t


def build_contract_pdf(*, company, client, loan, collaterals: Iterable) -> bytes:
    """Construye el contrato PDF y devuelve los bytes.

    ``company``/``client``/``loan`` son modelos SQLAlchemy; ``collaterals``
    es iterable de modelos Collateral (solo se listan las activas).
    """
    terms = terms_from_dict(loan.terms_snapshot)
    schedule = build_schedule(terms)
    currency = str(loan.terms_snapshot.get("currency", "DOP"))
    st = _styles()

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=LETTER,
        leftMargin=2 * cm, rightMargin=2 * cm,
        topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title=f"Contrato de préstamo {loan.id}",
        author=str(company.name),
    )

    story: list = []
    story.append(Paragraph("CONTRATO DE PRÉSTAMO (MUTUO)", st["title"]))
    story.append(Paragraph(
        f"Emisión: {date.today().isoformat()} · Identificador: {loan.id}",
        st["small"]))
    story.append(Spacer(1, 0.4 * cm))

    # Partes
    story.append(Paragraph("1. PARTES", st["h2"]))
    doc_label = {"cedula": "Cédula", "rnc": "RNC",
                 "pasaporte": "Pasaporte"}.get(
        getattr(client, "document_type", "") or "", "Documento")
    borrower_lines = [
        f"<b>Prestamista:</b> {company.name}"
        + (f" — RNC: {company.rnc}" if getattr(company, "rnc", None) else ""),
        f"<b>Prestatario:</b> {client.full_name}"
        f" — {doc_label} N.º: {client.document_number}",
    ]
    if getattr(client, "phone", None):
        borrower_lines.append(f"Teléfono: {client.phone}")
    if getattr(client, "email", None):
        borrower_lines.append(f"Email: {client.email}")
    story.append(Paragraph("<br/>".join(borrower_lines), st["body"]))
    story.append(Spacer(1, 0.3 * cm))

    # Condiciones
    story.append(Paragraph("2. CONDICIONES FINANCIERAS", st["h2"]))
    start = terms.start_date
    rows = [
        ("Producto", str(loan.product_name)),
        ("Monto principal", _fmt_money(terms.principal, currency)),
        ("Tasa de interés", _fmt_rate(terms.annual_rate_pct)),
        ("Tipo de interés", _INTEREST_LABELS.get(
            terms.interest_type.value, terms.interest_type.value)),
        ("Base de tasa", terms.rate_basis.value),
        ("Periodicidad", terms.periodicity.value),
        ("Sistema de amortización", _METHOD_LABELS.get(
            terms.method.value, terms.method.value)),
        ("Número de cuotas", str(terms.installments)),
        ("Fecha de desembolso (período 0)",
         start.isoformat() if start else "—"),
        ("Vencimiento cuota 1",
         schedule.lines[0].due_date.isoformat() if schedule.lines else "—"),
        ("Periodos de gracia", str(terms.grace_periods)),
        ("Gracia de mora (días)", str(terms.grace_days)),
        ("Tasa diaria de mora", _fmt_rate(terms.late_fee_daily_rate_pct)
         if Decimal(terms.late_fee_daily_rate_pct) else "Sin mora proporcional"),
        ("Estrategia de redondeo", terms.round_strategy.value),
    ]
    story.append(_kv_table(rows))
    story.append(Spacer(1, 0.3 * cm))

    # Garantías
    active_cols = [c for c in collaterals if c.status == "active"]
    story.append(Paragraph("3. GARANTÍAS", st["h2"]))
    if active_cols:
        data = [["Tipo", "Descripción", "Referencia", "Valor estimado"]]
        for c in active_cols:
            data.append([
                _TYPE_LABELS.get(c.type, c.type),
                c.description,
                c.reference or "—",
                _fmt_money(Decimal(c.estimated_value), c.currency)
                if c.estimated_value is not None else "—",
            ])
        t = Table(data, colWidths=[3 * cm, 8 * cm, 3 * cm, 3.5 * cm],
                  repeatRows=1)
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F7FA")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story.append(t)
    else:
        story.append(Paragraph("Préstamo sin garantías reales registradas.",
                               st["body"]))
    story.append(Spacer(1, 0.3 * cm))

    # Tabla de amortización
    story.append(Paragraph("4. TABLA DE AMORTIZACIÓN", st["h2"]))
    story.append(_schedule_table(schedule.lines, currency))
    story.append(Spacer(1, 0.3 * cm))

    # Firmas
    story.append(Paragraph("5. FIRMAS", st["h2"]))
    sig = Table([
        ["", ""],
        ["_______________________________", "_______________________________"],
        [f"Prestatario: {client.full_name}", f"Prestamista: {company.name}"],
        ["Fecha: __________________", "Fecha: __________________"],
    ], colWidths=[8.2 * cm, 8.2 * cm])
    sig.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(sig)
    story.append(Spacer(1, 0.4 * cm))
    story.append(Paragraph(
        "Documento generado electrónicamente por FINANZA PRO. Las condiciones "
        "financieras descritas corresponden al snapshot firmado del préstamo.",
        st["small"]))

    doc.build(story)
    return buf.getvalue()