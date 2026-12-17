"""Préstamos: ciclo de vida completo sobre el motor financiero.

Las condiciones financieras son un snapshot inmutable (terms_snapshot JSON);
el estado vivo (saldo, mora, pagado) NO se persiste: se deriva en tiempo de
lectura reconstruyendo la tabla con el motor y aplicando los pagos registrados.
"""
from __future__ import annotations

from datetime import date

from fastapi import (APIRouter, Depends, HTTPException, Query, Request,
                     Response, status)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.services import notify
from app.db import get_db
from app.models import utcnow
from app.engine import (
    early_settlement,
    recalculate_after_payment,
    terms_to_dict,
)
from app.rbac import Permission
from app.services.reports import rebuild_view

router = APIRouter(prefix="/api", tags=["loans"])


def _get_loan(db: Session, user: models.User, loan_id: str) -> models.Loan:
    """Préstamo de la empresa del usuario; cross-company → 404."""
    loan = db.scalar(
        select(models.Loan).where(
            models.Loan.id == loan_id,
            models.Loan.company_id == user.company_id,
        )
    )
    if loan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Préstamo no encontrado")
    return loan


def _get_client(db: Session, user: models.User, client_id: str) -> models.Client:
    client = db.scalar(
        select(models.Client).where(
            models.Client.id == client_id,
            models.Client.company_id == user.company_id,
        )
    )
    if client is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Cliente no encontrado")
    return client


def _rebuild_view(db: Session, loan: models.Loan):
    """Reconstruye la tabla de amortización y aplica los pagos registrados.

    Delega en el helper compartido ``app.services.reports.rebuild_view``
    (fuente única de verdad: terms_snapshot + loan_payments).
    """
    return rebuild_view(db, loan)


@router.post("/loans", response_model=schemas.LoanOut,
             status_code=status.HTTP_201_CREATED)
def create_loan(body: schemas.LoanCreate, request: Request,
                db: Session = Depends(get_db),
                user: models.User = Depends(deps.require_permission(
                    Permission.loan_write))):
    _get_client(db, user, body.client_id)  # 404 si no es de esta empresa
    terms = body.terms.to_engine_terms()
    loan = models.Loan(
        company_id=user.company_id,
        client_id=body.client_id,
        product_name=body.product_name.strip(),
        status="pending",
        terms_snapshot=terms_to_dict(terms),
        notes=body.notes,
    )
    db.add(loan)
    db.flush()
    deps.audit(db, user, "loan.created", entity="loan", entity_id=loan.id,
               detail=body.product_name,
               ip_address=request.client.host if request.client else None)
    return schemas.LoanOut.model_validate(loan)


@router.get("/loans", response_model=list[schemas.LoanOut])
def list_loans(
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.loan_read)),
    status_filter: str | None = Query(default=None, alias="status"),
    client_id: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    stmt = select(models.Loan).where(models.Loan.company_id == user.company_id)
    if status_filter:
        stmt = stmt.where(models.Loan.status == status_filter)
    if client_id:
        stmt = stmt.where(models.Loan.client_id == client_id)
    if q:
        stmt = stmt.where(models.Loan.product_name.ilike(f"%{q}%"))
    stmt = stmt.order_by(models.Loan.created_at.desc()).offset(offset).limit(limit)
    deps.set_total_count(response, db, stmt)
    return [schemas.LoanOut.model_validate(l) for l in db.scalars(stmt)]


@router.get("/loans/{loan_id}", response_model=schemas.LoanOut)
def get_loan(loan_id: str, request: Request, db: Session = Depends(get_db),
             user: models.User = Depends(deps.require_permission(
                 Permission.loan_read))):
    loan = _get_loan(db, user, loan_id)
    return schemas.LoanOut.model_validate(loan)


@router.patch("/loans/{loan_id}", response_model=schemas.LoanOut)
def update_loan(loan_id: str, body: schemas.LoanUpdate, request: Request,
                db: Session = Depends(get_db),
                user: models.User = Depends(deps.require_permission(
                    Permission.loan_write))):
    """Solo metadatos; las condiciones son snapshot inmutable."""
    loan = _get_loan(db, user, loan_id)
    if loan.status == "paid_off":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Préstamo liquidado; no admite cambios")
    if body.product_name is not None:
        loan.product_name = body.product_name.strip()
    if body.notes is not None:
        loan.notes = body.notes
    db.flush()
    deps.audit(db, user, "loan.updated", entity="loan", entity_id=loan.id,
               detail=body.product_name,
               ip_address=request.client.host if request.client else None)
    return schemas.LoanOut.model_validate(loan)


@router.post("/loans/{loan_id}/approve", response_model=schemas.LoanOut)
def approve_loan(loan_id: str, request: Request, db: Session = Depends(get_db),
                 user: models.User = Depends(deps.require_permission(
                     Permission.loan_approve))):
    """Aprueba un préstamo pendiente: pasa a activo y sella el aprobador."""
    loan = _get_loan(db, user, loan_id)
    if loan.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Préstamo en estado '{loan.status}'; solo se aprueban pendientes")
    loan.status = "active"
    loan.approved_at = utcnow()
    loan.approved_by = user.id
    db.flush()
    # Asiento automático de desembolso (Fase 11): debe CxC / haber Caja.
    from app.services import ledger
    ledger.post_disbursement(db, company_id=user.company_id, loan_id=loan.id,
                             principal=loan.terms_snapshot.get("principal", "0"),
                             created_by=user.id)
    deps.audit(db, user, "loan.approved", entity="loan", entity_id=loan.id,
               ip_address=request.client.host if request.client else None)
    # Fase 14: notificar al equipo de cobranza (collection_manage).
    notify.notify_roles(db, user.company_id, notify.COLLECTION_ROLES,
                        "loan.approved", "Préstamo aprobado",
                        f"El préstamo {loan.id} ({loan.product_name}) fue "
                        "aprobado y desembolsado.")
    # Fase 26: notificar al cliente de portal (si tiene cuenta).
    notify.notify_client(db, user.company_id,
                         notify.client_email_for_loan(db, loan),
                         "loan.approved", "Préstamo aprobado",
                         f"Su préstamo {loan.id} fue aprobado y "
                         "desembolsado.")
    return schemas.LoanOut.model_validate(loan)


@router.post("/loans/{loan_id}/restructure", response_model=schemas.LoanOut)
def restructure_loan(loan_id: str, body: schemas.RestructureIn,
                     request: Request, db: Session = Depends(get_db),
                     user: models.User = Depends(deps.require_permission(
                         Permission.loan_restructure))):
    """Reestructuración: recalcula la tabla tras un pago grande / impago.

    Reemplaza el snapshot de condiciones por la tabla recalculada. El
    histórico de pagos se conserva; el estado vivo se deriva del nuevo
    snapshot (los sobrepagos quedan como crédito no aplicado en el motor).
    """
    loan = _get_loan(db, user, loan_id)
    if loan.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Solo se reestructuran préstamos activos")
    view = _rebuild_view(db, loan)
    new_sched = recalculate_after_payment(view, strategy=body.strategy)
    if new_sched is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "La cartera está liquidada; nada que reestructurar")
    loan.terms_snapshot = terms_to_dict(new_sched.terms)
    db.flush()
    deps.audit(db, user, "loan.restructured", entity="loan",
               entity_id=loan.id, detail=body.strategy,
               ip_address=request.client.host if request.client else None)
    # Fase 14: notificar al equipo de cobranza.
    notify.notify_roles(db, user.company_id, notify.COLLECTION_ROLES,
                        "loan.restructured", "Préstamo reestructurado",
                        f"El préstamo {loan.id} fue reestructurado "
                        f"(estrategia: {body.strategy}).")
    # Fase 26: notificar al cliente de portal (si tiene cuenta).
    notify.notify_client(db, user.company_id,
                         notify.client_email_for_loan(db, loan),
                         "loan.restructured", "Préstamo reestructurado",
                         f"Su préstamo {loan.id} fue reestructurado "
                         f"(estrategia: {body.strategy}).")
    return schemas.LoanOut.model_validate(loan)


@router.post("/loans/{loan_id}/payments", response_model=schemas.PaymentOut,
             status_code=status.HTTP_201_CREATED)
def register_payment(loan_id: str, body: schemas.PaymentCreate,
                     request: Request, db: Session = Depends(get_db),
                     user: models.User = Depends(deps.require_permission(
                         Permission.payment_register))):
    """Registra un pago y lo aplica al préstamo (inmutable tras creado)."""
    from decimal import Decimal

    loan = _get_loan(db, user, loan_id)
    if loan.status not in ("active", "overdue"):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Solo se aceptan pagos de préstamos activos")
    amount = Decimal(body.amount)
    if amount <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "El importe del pago debe ser positivo")
    # Estado ANTES del pago: sirve para derivar la imputación contable.
    view_before = _rebuild_view(db, loan)
    payment = models.LoanPayment(
        company_id=user.company_id,
        loan_id=loan.id,
        amount=amount,
        payment_date=body.payment_date,
        method=body.method,
        is_extraordinary=body.is_extraordinary,
        notes=body.notes,
    )
    db.add(payment)
    db.flush()
    deps.audit(db, user, "payment.registered", entity="payment",
               entity_id=payment.id, detail=f"loan={loan.id} amount={amount}",
               ip_address=request.client.host if request.client else None)
    # Fase 14: notificar al equipo de cobranza.
    notify.notify_roles(db, user.company_id, notify.COLLECTION_ROLES,
                        "payment.registered", "Pago registrado",
                        f"Se registró un pago de {amount} al préstamo "
                        f"{loan.id}.")
    # Fase 26: notificar al cliente de portal (si tiene cuenta).
    notify.notify_client(db, user.company_id,
                         notify.client_email_for_loan(db, loan),
                         "payment.registered", "Pago registrado",
                         f"Se registró un pago de {amount} en su préstamo "
                         f"{loan.id}.")
    # Estado DESPUÉS del pago.
    view = _rebuild_view(db, loan)
    # Asiento automático de cobro (Fase 11): debe Caja el total; abonos a
    # intereses/capital según el delta real del motor; sobrante → 2100.
    from app.services import ledger
    interest_delta = view_before.unpaid_interest - view.unpaid_interest
    principal_delta = view_before.unpaid_principal - view.unpaid_principal
    ledger.post_payment(
        db, company_id=user.company_id, loan_id=loan.id, amount=amount,
        interest_part=interest_delta, principal_part=principal_delta,
        created_by=user.id)
    if view.status == "PAID_OFF":
        loan.status = "paid_off"
        loan.closed_at = utcnow()
        db.flush()
        deps.audit(db, user, "loan.closed", entity="loan", entity_id=loan.id,
                   detail="PAID_OFF",
                   ip_address=request.client.host if request.client else None)
        # Fase 14: notificar liquidación al equipo de cobranza.
        notify.notify_roles(db, user.company_id, notify.COLLECTION_ROLES,
                            "loan.settled", "Préstamo liquidado",
                            f"El préstamo {loan.id} quedó totalmente "
                            "liquidado.")
        # Fase 26: notificar al cliente de portal (si tiene cuenta).
        notify.notify_client(db, user.company_id,
                             notify.client_email_for_loan(db, loan),
                             "loan.settled", "Préstamo liquidado",
                             f"Su préstamo {loan.id} quedó totalmente "
                             "liquidado.")
    return schemas.PaymentOut.model_validate(payment)


@router.get("/loans/{loan_id}/status", response_model=schemas.LoanStatusOut)
def loan_status(loan_id: str, request: Request, db: Session = Depends(get_db),
                user: models.User = Depends(deps.require_permission(
                    Permission.loan_read))):
    """Estado vivo derivado del motor: saldo, mora, líneas y crédito."""
    loan = _get_loan(db, user, loan_id)
    view = _rebuild_view(db, loan)
    return schemas.LoanStatusOut(
        loan_id=loan.id,
        status=view.status,
        current_balance=str(view.current_balance),
        total_paid=str(view.total_paid),
        overdue_amount=str(view.overdue_amount),
        max_days_overdue=view.max_days_overdue,
        unapplied_credit=str(view.unapplied_credit),
        paid_lines=view.paid_lines,
        overdue_lines=view.overdue_lines,
        unpaid_interest=str(view.unpaid_interest),
        unpaid_principal=str(view.unpaid_principal),
        lines=[schemas.ScheduleLineOut.from_engine_line(l)
               for l in view.schedule.lines],
    )


@router.get("/loans/{loan_id}/settlement", response_model=schemas.SettlementOut)
def loan_settlement(loan_id: str, request: Request,
                    as_of: date | None = Query(default=None,
                                                description="Fecha YYYY-MM-DD"),
                    include_late_fees: bool = Query(default=False),
                    db: Session = Depends(get_db),
                    user: models.User = Depends(deps.require_permission(
                        Permission.loan_read))):
    """Liquidación anticipada: cuánto falta para cancelar el préstamo."""
    loan = _get_loan(db, user, loan_id)
    # P0.5 (Fase 23): as_of se declara como date → FastAPI valida el formato
    # y devuelve 422 en vez de 500 con un valor inválido.
    # apply_payment muta las líneas in-place (estado vivo); early_settlement
    # deriva de ese estado, por lo que el saldo refleja los pagos registrados.
    view = _rebuild_view(db, loan)
    result = early_settlement(view.schedule, as_of=as_of,
                              include_late_fees=include_late_fees)
    return schemas.SettlementOut(
        capital_balance=str(result["capital_balance"]),
        interest_pending=str(result["interest_pending"]),
        late_fees=str(result["late_fees"]),
        total_payoff=str(result["total_payoff"]),
        as_of=result["as_of"],
    )


@router.get("/loans/{loan_id}/payments", response_model=list[schemas.PaymentOut])
def list_loan_payments(loan_id: str,
                       db: Session = Depends(get_db),
                       user: models.User = Depends(deps.require_permission(
                           Permission.loan_read))):
    """Pagos registrados de un préstamo (orden: payment_date, id).

    Fase 5: alimenta la tabla de pagos del panel staff y los botones de
    descarga de recibos. RBAC: loan_read (mismo umbral que los PDF).
    """
    loan = _get_loan(db, user, loan_id)
    rows = db.scalars(
        select(models.LoanPayment).where(
            models.LoanPayment.company_id == loan.company_id,
            models.LoanPayment.loan_id == loan.id,
        ).order_by(models.LoanPayment.payment_date,
                    models.LoanPayment.id)
    ).all()
    return [schemas.PaymentOut.model_validate(p) for p in rows]


@router.get("/loans/{loan_id}/contract.pdf")
def loan_contract_pdf(loan_id: str, request: Request,
                      db: Session = Depends(get_db),
                      user: models.User = Depends(deps.require_permission(
                          Permission.loan_read))):
    """Contrato de préstamo en PDF (Fase 10).

    Generado desde el snapshot firmado + tabla teórica del motor; incluye
    garantías activas y bloque de firmas. RBAC: loan_read.
    """
    from app.services.contract_pdf import build_contract_pdf

    loan = _get_loan(db, user, loan_id)
    company = db.get(models.Company, loan.company_id)
    collaterals = db.scalars(
        select(models.Collateral).where(
            models.Collateral.loan_id == loan.id,
            models.Collateral.company_id == loan.company_id,
        )
    ).all()
    pdf = build_contract_pdf(company=company, client=loan.client,
                              loan=loan, collaterals=collaterals)
    deps.audit(db, user, "loan.contract_generated", entity="loan",
               entity_id=loan.id,
               ip_address=request.client.host if request.client else None)
    db.commit()
    filename = f"contrato-{loan.id}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

# ---------------------------------------------------------------------------
# Fase 5: documentos informativos de marca (PDF). RBAC: loan_read. El estado
# vivo se deriva con rebuild_view (fuente única de verdad); el logo se resuelve
# con degradación elegante (None si falta/corrompe).
# ---------------------------------------------------------------------------


def _pdf_response(pdf: bytes, filename: str) -> Response:
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/loans/{loan_id}/certificate.pdf")
def loan_certificate_pdf(loan_id: str, request: Request,
                         db: Session = Depends(get_db),
                         user: models.User = Depends(deps.require_permission(
                             Permission.loan_read))):
    """Certificado de préstamo: condiciones + estado vivo del motor (Fase 5)."""
    from app.services import files as files_svc
    from app.services.documents_pdf import build_certificate_pdf

    loan = _get_loan(db, user, loan_id)
    company = db.get(models.Company, loan.company_id)
    view = _rebuild_view(db, loan)
    pdf = build_certificate_pdf(
        company=company, client=loan.client, loan=loan, view=view,
        logo_bytes=files_svc.logo_bytes_for(db, company))
    deps.audit(db, user, "loan.certificate_generated", entity="loan",
               entity_id=loan.id,
               ip_address=request.client.host if request.client else None)
    db.commit()
    return _pdf_response(pdf, f"certificado-{loan.id}.pdf")


@router.get("/loans/{loan_id}/payments/{payment_id}/receipt.pdf")
def payment_receipt_pdf(loan_id: str, payment_id: str,
                        request: Request, db: Session = Depends(get_db),
                        user: models.User = Depends(deps.require_permission(
                            Permission.loan_read))):
    """Recibo de un pago individual con contexto del préstamo/cliente (Fase 5).

    El pago debe pertenecer al préstamo indicado; si no → 404 (sin fuga de
    existencia: el aislamiento por empresa ya se aplicó en _get_loan).
    """
    from app.services import files as files_svc
    from app.services.documents_pdf import build_receipt_pdf

    loan = _get_loan(db, user, loan_id)
    company = db.get(models.Company, loan.company_id)
    payment = db.scalar(
        select(models.LoanPayment).where(
            models.LoanPayment.id == payment_id,
            models.LoanPayment.loan_id == loan.id,
            models.LoanPayment.company_id == loan.company_id,
        )
    )
    if payment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pago no encontrado")
    pdf = build_receipt_pdf(
        company=company, client=loan.client, loan=loan, payment=payment,
        logo_bytes=files_svc.logo_bytes_for(db, company))
    deps.audit(db, user, "payment.receipt_generated", entity="payment",
               entity_id=payment.id, detail=f"loan={loan.id}",
               ip_address=request.client.host if request.client else None)
    db.commit()
    return _pdf_response(pdf, f"recibo-{payment.id}.pdf")


@router.get("/loans/{loan_id}/balance-letter.pdf")
def loan_balance_letter_pdf(loan_id: str, request: Request,
                            db: Session = Depends(get_db),
                            user: models.User = Depends(deps.require_permission(
                                Permission.loan_read))):
    """Carta de saldo: situación de cuenta actual + tabla (Fase 5)."""
    from app.services import files as files_svc
    from app.services.documents_pdf import build_balance_letter_pdf

    loan = _get_loan(db, user, loan_id)
    company = db.get(models.Company, loan.company_id)
    view = _rebuild_view(db, loan)
    pdf = build_balance_letter_pdf(
        company=company, client=loan.client, loan=loan, view=view,
        logo_bytes=files_svc.logo_bytes_for(db, company))
    deps.audit(db, user, "loan.balance_letter_generated", entity="loan",
               entity_id=loan.id,
               ip_address=request.client.host if request.client else None)
    db.commit()
    return _pdf_response(pdf, f"carta-saldo-{loan.id}.pdf")
