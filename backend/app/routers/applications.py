"""Solicitudes digitales de préstamo (Fase 8).

Flujo: el solicitante envía su solicitud por el enlace público de la empresa
(`POST /api/public/applications/{token}`, sin autenticación). El staff la
revisa (`loan_read` para leer; `loan_approve` para decidir). Al aprobar:

1. Se crea o reutiliza el Client (único por company+documento).
2. Se genera el snapshot de condiciones del Loan desde las condiciones
   solicitadas (start_date = fecha de aprobación = desembolso). El Loan
   nace en status "pending"; activarlo es la operación estándar de préstamos.

La moneda NO se acepta del formulario público: se fija desde Company.currency.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.models import CompanyStatus, utcnow
from app.engine import LoanTerms, terms_to_dict
from app.routers.financial_settings import get_or_create_settings
from app.services import notify
from app.rbac import Permission

router = APIRouter(prefix="/api", tags=["applications"])


def _get_application(db: Session, user: models.User,
                     application_id: str,
                     for_update: bool = False) -> models.LoanApplication:
    """Solicitud de la empresa del usuario; cross-company → 404.

    P0.2 (Fase 23): con for_update=True la fila se bloquea hasta el commit
    (SELECT ... FOR UPDATE). En PostgreSQL serializa dos aprobaciones
    concurrentes de la misma solicitud; SQLite ignora FOR UPDATE silenciosamente
    (su escritura ya es de un solo hilo), por lo que el parámetro es inocuo allí.
    """
    stmt = select(models.LoanApplication).where(
        models.LoanApplication.id == application_id,
        models.LoanApplication.company_id == user.company_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    app_ = db.scalar(stmt)
    if app_ is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Solicitud no encontrada")
    return app_


def _get_pending(app_: models.LoanApplication) -> None:
    if app_.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "La solicitud ya fue decidida")


# ---------------------------------------------------------------------------
# Enlace público (solo company_admin: es un secreto de empresa)
# ---------------------------------------------------------------------------


@router.get("/applications/public-link", response_model=schemas.PublicLinkOut)
def public_link(db: Session = Depends(get_db),
                user: models.User = Depends(deps.require_permission(
                    Permission.company_manage))):
    cid = deps.ensure_company(user)
    company = db.get(models.Company, cid)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Empresa no encontrada")
    return schemas.PublicLinkOut(
        token=company.application_token,
        url=f"/api/public/applications/{company.application_token}")


# ---------------------------------------------------------------------------
# Público: envío de solicitud (sin autenticación)
# ---------------------------------------------------------------------------


@router.post("/public/applications/{token}",
             response_model=schemas.ApplicationOut,
             status_code=status.HTTP_201_CREATED)
def submit_public_application(token: str,
                              body: schemas.PublicApplicationCreate,
                              request: Request,
                              db: Session = Depends(get_db)):
    """Enlace público por empresa. Token inválido o empresa no activa → 404
    (no se filtra si el token existe pero la empresa está suspendida)."""
    company = db.scalar(
        select(models.Company).where(
            models.Company.application_token == token,
            models.Company.status == models.CompanyStatus.active,
        )
    )
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Enlace de solicitudes no disponible")
    # El producto ya no lo elige el cliente: el servidor deriva el valor.
    product = schemas.resolve_product_name(body.product_name)
    app_ = models.LoanApplication(
        company_id=company.id,
        status="pending",
        document_type=body.document_type,
        document_number=body.document_number.strip(),
        first_name=body.first_name.strip() if body.first_name else None,
        last_name=body.last_name.strip() if body.last_name else None,
        name=body.name.strip() if body.name else None,
        phone=body.phone.strip() if body.phone else None,
        email=body.email if body.email else None,
        product_name=product,
        amount=Decimal(body.amount),
        currency=company.currency,  # nunca confiar en el cliente
        interest_type=body.interest_type,
        rate_pct=Decimal(body.rate_pct),
        rate_basis=body.rate_basis,
        periodicity=body.periodicity,
        installments=body.installments,
        method=body.method,
        notes=body.notes,
        # Fase 25: garantía opcional elegida por el solicitante.
        collateral_type=body.collateral_type,
        collateral_description=body.collateral_description,
        collateral_value=(Decimal(body.collateral_value)
                          if body.collateral_value else None),
        collateral_reference=body.collateral_reference,
    )
    db.add(app_)
    db.flush()
    deps.audit(db, None, "application.submitted", entity="loan_application",
               entity_id=app_.id,
               detail=f"{body.document_type}:{body.document_number}",
               ip_address=request.client.host if request.client else None)
    # Fase 14: notificar a quienes aprueban crédito (rol loan_approve).
    notify.notify_roles(db, company.id, notify.CREDIT_ROLES,
                        "application.submitted",
                        "Nueva solicitud de préstamo",
                        f"El solicitante {body.document_number} pidió "
                        f"{product} por {body.amount}.",
                        entity="loan_application", entity_id=app_.id)
    return schemas.ApplicationOut.model_validate(app_)


# ---------------------------------------------------------------------------
# Staff: revisión y decisión
# ---------------------------------------------------------------------------


@router.get("/applications", response_model=list[schemas.ApplicationOut])
def list_applications(
    status_filter: str | None = Query(default=None, alias="status",
                                       pattern="^(pending|approved|rejected)$"),
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(
        Permission.loan_read))):
    stmt = select(models.LoanApplication).where(
        models.LoanApplication.company_id == user.company_id)
    if status_filter:
        stmt = stmt.where(models.LoanApplication.status == status_filter)
    stmt = stmt.order_by(models.LoanApplication.created_at.desc())
    return [schemas.ApplicationOut.model_validate(a)
            for a in db.scalars(stmt)]


@router.get("/applications/{application_id}",
            response_model=schemas.ApplicationOut)
def get_application(application_id: str, db: Session = Depends(get_db),
                     user: models.User = Depends(deps.require_permission(
                         Permission.loan_read))):
    app_ = _get_application(db, user, application_id)
    return schemas.ApplicationOut.model_validate(app_)


@router.post("/applications/{application_id}/approve",
             response_model=schemas.ApplicationOut)
def approve_application(application_id: str,
                        body: schemas.ApplicationDecisionIn,
                        request: Request, db: Session = Depends(get_db),
                        user: models.User = Depends(deps.require_permission(
                            Permission.loan_approve))):
    """Convierte la solicitud en Client + Loan (pending).

    El snapshot de condiciones se genera aquí desde las condiciones
    solicitadas; el Loan nace "pending" y se activa con el flujo estándar
    de préstamos (conserva así su auditoría approved_by).

    P0.2 (Fase 23): la solicitud se bloquea (FOR UPDATE) y cualquier
    IntegrityError (p.ej. dos aprobaciones concurrentes que crean el mismo
    Client) se traduce en 409 en vez de 500.
    """
    app_ = _get_application(db, user, application_id, for_update=True)
    _get_pending(app_)

    try:
        # Cliente: reutilizar por UniqueConstraint company+documento si existe.
        client = db.scalar(
            select(models.Client).where(
                models.Client.company_id == app_.company_id,
                models.Client.document_type == app_.document_type,
                models.Client.document_number == app_.document_number,
            )
        )
        if client is None:
            client = models.Client(
                company_id=app_.company_id,
                document_type=app_.document_type,
                document_number=app_.document_number,
                first_name=app_.first_name,
                last_name=app_.last_name,
                name=app_.name,
                phone=app_.phone,
            )
            db.add(client)
            db.flush()  # genera client.id (default new_id se aplica en flush)
        else:
            client.is_active = True  # reactivar si fue desactivado

        # Snapshot de condiciones desde lo solicitado (start_date =
        # desembolso). La solicitud sólo lleva las condiciones financieras
        # pedidas; el resto (redondeo, mora, días de gracia) se PRE-LLena
        # desde la configuración financiera de la empresa (Fase 24): esas
        # reglas viven exclusivamente en el panel proveedor. El snapshot
        # resultante queda inmutable y sigue siendo la fuente de verdad.
        fin_settings = get_or_create_settings(db, app_.company_id)
        terms = LoanTerms(
            principal=app_.amount,
            annual_rate_pct=app_.rate_pct,
            interest_type=app_.interest_type,
            rate_basis=app_.rate_basis,
            periodicity=app_.periodicity,
            method=app_.method,
            installments=app_.installments,
            start_date=utcnow().date(),
            grace_days=fin_settings.grace_days,
            late_fee_daily_rate_pct=fin_settings.late_fee_daily_rate_pct,
            round_strategy=fin_settings.default_round_strategy,
        )
        loan = models.Loan(
            company_id=app_.company_id,
            client_id=client.id,
            product_name=app_.product_name,
            status="pending",
            terms_snapshot=terms_to_dict(terms),
            notes=app_.notes,
        )
        db.add(loan)
        db.flush()

        app_.status = "approved"
        app_.decided_at = utcnow()
        app_.decided_by = user.id
        app_.decision_notes = body.notes
        app_.loan_id = loan.id
        app_.client_id = client.id
        db.flush()

        # Fase 25: si el solicitante declaró garantía, se materializa aquí como
        # Collateral (active) y se re-vinculan las fotos que subió al portal
        # (CompanyFile con application_id) hacia la nueva garantía.
        if app_.collateral_type:
            col = models.Collateral(
                company_id=app_.company_id,
                loan_id=loan.id,
                type=app_.collateral_type,
                description=app_.collateral_description
                or "Garantía asociada a la solicitud aprobada",
                estimated_value=app_.collateral_value,
                currency=app_.currency,
                reference=app_.collateral_reference,
            )
            db.add(col)
            db.flush()  # genera col.id
            files = db.scalars(
                select(models.CompanyFile).where(
                    models.CompanyFile.company_id == app_.company_id,
                    models.CompanyFile.kind == models.FileKind.collateral_image,
                    models.CompanyFile.application_id == app_.id,
                )
            ).all()
            for f in files:
                f.collateral_id = col.id
            db.flush()
    except IntegrityError:
        # Carrera resuelta: otra transacción ya creó el Client/Loan o decidio
        # la solicitud. Se revierte todo y se responde 409 (no 500).
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "La solicitud ya fue decidida o hay un cambio concurrente; recarga la lista")
    deps.audit(db, user, "application.approved", entity="loan_application",
               entity_id=app_.id,
               detail=f"client={client.id} loan={loan.id}",
               ip_address=request.client.host if request.client else None)
    return schemas.ApplicationOut.model_validate(app_)


@router.post("/applications/{application_id}/reject",
             response_model=schemas.ApplicationOut)
def reject_application(application_id: str,
                        body: schemas.ApplicationDecisionIn,
                        request: Request, db: Session = Depends(get_db),
                        user: models.User = Depends(deps.require_permission(
                            Permission.loan_approve))):
    app_ = _get_application(db, user, application_id, for_update=True)
    _get_pending(app_)
    app_.status = "rejected"
    app_.decided_at = utcnow()
    app_.decided_by = user.id
    app_.decision_notes = body.notes
    db.flush()
    deps.audit(db, user, "application.rejected", entity="loan_application",
               entity_id=app_.id, detail=body.notes,
               ip_address=request.client.host if request.client else None)
    return schemas.ApplicationOut.model_validate(app_)