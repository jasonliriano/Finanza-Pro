"""Portal del cliente (Fase 24): rutas bajo ``/api/portal`` — puerto :3001.

Superficie pública/autenticada del prestatario:

- ``POST /api/portal/register``: auto-registro con código de invitación
  (público; el código lo genera la empresa en el panel proveedor).
- ``POST /api/portal/applications``: solicitud de préstamo autenticada.
- ``GET /api/portal/my-loans`` (+ detalle): solo datos del propio cliente.
- ``POST /api/portal/simulate``: simulador sin persistencia.

Vínculo portal User ↔ Client: cadena derivada del email (sin DDL).
``User.email`` es globalmente único; las solicitudes del portal fuerzan
``application.email = user.email`` server-side y "mis préstamos" se deriva
al leer vía ``loan_applications.email == user.email`` (+ aislamiento por
company_id), resolviendo ``application.client_id`` → loans.

Las condiciones financieras (método, tasa, periodicidad, redondeo, mora)
las fija EXCLUSIVAMENTE la configuración financiera de la empresa en el
servidor: el cliente solo aporta identificación, monto, plazo y notas.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import (APIRouter, Depends, HTTPException, Query, Request,
                     Response, status)
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.engine import LoanTerms, build_schedule, terms_to_dict
from app.rbac import Permission
from app.services import notify
from app.services.reports import rebuild_view
from app.routers.auth import _issue_tokens
from app.routers.financial_settings import get_or_create_settings
from app.security import hash_password

router = APIRouter(prefix="/api/portal", tags=["portal"])


def _as_naive_utc(dt: datetime) -> datetime:
    """Normaliza a naive UTC (SQLite no conserva tzinfo al leer)."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


# ---------------------------------------------------------------------------
# Auto-registro con código de invitación (público)
# ---------------------------------------------------------------------------


@router.post("/register", response_model=schemas.TokenPair,
             status_code=status.HTTP_201_CREATED)
def portal_register(body: schemas.PortalRegisterIn, request: Request,
                    db: Session = Depends(get_db)):
    """Crea un usuario cliente ligado a la empresa del código de invitación.

    Validación atómica en una sola transacción (get_db hace commit al
    terminar y rollback ante cualquier excepción): un código inválido,
    revocado, caducado o agotado NUNCA llega a crear usuario. El código se
    bloquea (FOR UPDATE) antes de incrementarlo: en PostgreSQL serializa dos
    registros concurrentes del último uso disponible; SQLite ignora FOR
    UPDATE silenciosamente (su escritura ya es de un solo hilo).
    """
    ip = request.client.host if request.client else None
    code = db.scalar(
        select(models.InviteCode)
        .where(models.InviteCode.code == body.code)
        .with_for_update())
    if code is None:
        # Mensaje genérico a propósito: no se filtra si el código existe.
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Código de invitación no válido")
    if not code.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Código de invitación revocado")
    now = datetime.now(timezone.utc)
    if code.expires_at is not None and \
            _as_naive_utc(code.expires_at) < _as_naive_utc(now):
        raise HTTPException(status.HTTP_410_GONE,
                            "Código de invitación caducado")
    if code.uses >= code.max_uses:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Código de invitación agotado")

    company = db.get(models.Company, code.company_id)
    if company is None or company.status != models.CompanyStatus.active:
        # No se filtra el estado real de la empresa (misma política que el
        # flujo público de solicitudes).
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Empresa no disponible")

    email = body.email.lower()  # login busca por email.lower()
    if db.scalar(select(models.User).where(models.User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Ya existe un usuario con ese email")

    user = models.User(
        company_id=company.id,
        email=email,
        password_hash=hash_password(body.password),
        full_name=body.full_name.strip(),
        role=models.UserRole.client,
    )
    db.add(user)
    db.flush()
    code.uses += 1
    deps.audit(db, user, "portal.registered", entity="user",
               entity_id=user.id,
               detail=f"invite_code:{code.id}", ip_address=ip)
    return _issue_tokens(db, user)


# ---------------------------------------------------------------------------
# Solicitudes de préstamo desde el portal autenticado
# ---------------------------------------------------------------------------


def _settings_rate_fields(
        settings_: models.CompanyFinancialSettings) -> dict:
    """Condiciones de tasa que el servidor fija desde el config de empresa.

    El cliente nunca elige método/tasa/periodicidad: las aporta el panel
    proveedor. ``interest_type`` se fija en ``outstanding`` para los cuatro
    métodos disponibles (en bullet/flat el saldo no se amortiza hasta el
    vencimiento, de modo que interés sobre saldo insoluto equivale a interés
    sobre capital inicial) y ``rate_basis`` en ``annual`` (el motor
    convierte a nominal simple r/ppy).
    """
    return {
        "interest_type": "outstanding",
        "rate_basis": "annual",
        "periodicity": settings_.default_periodicity,
        "method": settings_.default_method,
    }


@router.post("/applications", response_model=schemas.ApplicationOut,
             status_code=status.HTTP_201_CREATED)
def portal_submit_application(body: schemas.PortalApplicationIn,
                              request: Request,
                              db: Session = Depends(get_db),
                              user: models.User = Depends(
                                  deps.require_permission(
                                      Permission.portal_write))):
    """Solicitud de préstamo del cliente autenticado.

    Espeja el flujo público (``submit_public_application``) con dos
    diferencias deliberadas: el email de la solicitud se FUERZA al del
    usuario autenticado (es el vínculo que hace visibles sus préstamos en
    ``/my-loans``) y las condiciones financieras las fija el servidor desde
    la configuración financiera de la empresa, no el solicitante.
    """
    deps._assert_company_active(db, user)
    cid = deps.ensure_company(user)
    company = db.get(models.Company, cid)
    settings_ = get_or_create_settings(db, cid)
    rate = _settings_rate_fields(settings_)

    app_ = models.LoanApplication(
        company_id=cid,
        status="pending",
        document_type=body.document_type,
        document_number=body.document_number.strip(),
        first_name=body.first_name.strip() if body.first_name else None,
        last_name=body.last_name.strip() if body.last_name else None,
        name=body.name.strip() if body.name else None,
        phone=body.phone.strip() if body.phone else None,
        email=user.email,  # forzado: vínculo portal ↔ préstamos
        product_name=body.product_name.strip(),
        amount=Decimal(body.amount),
        currency=company.currency,  # nunca confiar en el cliente
        interest_type=rate["interest_type"],
        rate_pct=settings_.fixed_rate_pct,
        rate_basis=rate["rate_basis"],
        periodicity=rate["periodicity"],
        installments=body.installments,
        method=rate["method"],
        notes=body.notes,
    )
    db.add(app_)
    db.flush()
    deps.audit(db, user, "application.submitted",
               entity="loan_application", entity_id=app_.id,
               detail=f"{body.document_type}:{body.document_number}",
               ip_address=request.client.host if request.client else None)
    notify.notify_roles(db, cid, notify.CREDIT_ROLES,
                        "application.submitted",
                        "Nueva solicitud de préstamo (portal)",
                        f"El cliente {body.document_number} pidió "
                        f"{body.product_name.strip()} por {body.amount}.",
                        entity="loan_application", entity_id=app_.id)
    return schemas.ApplicationOut.model_validate(app_)


# ---------------------------------------------------------------------------
# Mis préstamos (derivados al leer; aislamiento 404 como el resto del API)
# ---------------------------------------------------------------------------


def _owned_loan_stmt(user: models.User):
    """Préstamos derivados: application con el email del usuario + su company.

    No se persiste vínculo User→Loan (política no-ALTER): se deriva en cada
    lectura uniendo ``loans`` con ``loan_applications`` por ``loan_id`` y
    filtrando por email (único global) y company_id (aislamiento
    multi-tenant existente).
    """
    return (
        select(models.Loan)
        .join(models.LoanApplication, and_(
            models.LoanApplication.loan_id == models.Loan.id,
            models.LoanApplication.email == user.email,
            models.LoanApplication.company_id == user.company_id,
        ))
        .where(models.Loan.company_id == user.company_id)
    )


@router.get("/my-loans", response_model=list[schemas.PortalLoanSummaryOut])
def portal_my_loans(response: Response,
                    limit: int = Query(default=50, ge=1, le=200),
                    offset: int = Query(default=0, ge=0),
                    db: Session = Depends(get_db),
                    user: models.User = Depends(
                        deps.require_permission(Permission.portal_read))):
    """Préstamos del cliente autenticado (solo datos propios).

    Visibles cuando existe una solicitud ligada a su email (vía portal o vía
    formulario público con el mismo email) ya decidida y convertida en
    préstamo. Paginado con header ``X-Total-Count`` (Fase 23).
    """
    company = db.get(models.Company, user.company_id) \
        if user.company_id else None
    currency = company.currency if company else ""
    stmt = _owned_loan_stmt(user).order_by(
        models.Loan.created_at.desc()).offset(offset).limit(limit)
    deps.set_total_count(response, db, stmt)
    return [
        schemas.PortalLoanSummaryOut(
            id=loan.id,
            product_name=loan.product_name,
            status=loan.status,
            principal=str(loan.terms_snapshot.get("principal", "0")),
            currency=currency,
            created_at=loan.created_at,
            approved_at=loan.approved_at,
        )
        for loan in db.scalars(stmt)
    ]


@router.get("/my-loans/{loan_id}", response_model=schemas.LoanStatusOut)
def portal_my_loan_detail(loan_id: str,
                          db: Session = Depends(get_db),
                          user: models.User = Depends(
                              deps.require_permission(Permission.portal_read))):
    """Detalle vivo de un préstamo propio (saldo, mora, líneas).

    Cross-company o préstamo ajeno → 404 (patrón de aislamiento 404-isolation
    idéntico al resto del API; no se confirma existencia).
    """
    loan = db.scalar(_owned_loan_stmt(user).where(
        models.Loan.id == loan_id))
    if loan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Préstamo no encontrado")
    view = rebuild_view(db, loan)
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


# ---------------------------------------------------------------------------
# Simulador (sin persistencia)
# ---------------------------------------------------------------------------


@router.post("/simulate", response_model=schemas.SimulateOut)
def portal_simulate(body: schemas.SimulateIn,
                    db: Session = Depends(get_db),
                    user: models.User = Depends(
                        deps.require_permission(Permission.portal_read))):
    """Simula una tabla de amortización con el config de la empresa.

    El cliente solo introduce monto y plazo; la tasa fija, el método, la
    periodicidad, el redondeo y la mora/gracia los aporta el servidor desde
    ``CompanyFinancialSettings`` (motor Decimal, sin duplicar en TS). Sin
    persistencia: no crea solicitud ni préstamo.
    """
    deps._assert_company_active(db, user)
    cid = deps.ensure_company(user)
    company = db.get(models.Company, cid)
    settings_ = get_or_create_settings(db, cid)
    rate = _settings_rate_fields(settings_)

    terms = LoanTerms(
        principal=Decimal(body.amount),
        annual_rate_pct=settings_.fixed_rate_pct,
        interest_type=rate["interest_type"],
        rate_basis=rate["rate_basis"],
        periodicity=rate["periodicity"],
        method=rate["method"],
        installments=body.installments,
        start_date=datetime.now(timezone.utc).date(),
        grace_periods=0,
        grace_days=settings_.grace_days,
        late_fee_daily_rate_pct=settings_.late_fee_daily_rate_pct,
        round_strategy=settings_.default_round_strategy,
    )
    sched = build_schedule(terms)
    return schemas.SimulateOut(
        currency=company.currency if company else "",
        terms=terms_to_dict(terms),
        lines=[schemas.ScheduleLineOut.from_engine_line(l)
               for l in sched.lines],
        total_interest=str(sched.total_interest),
        total_paid=str(sched.total_paid),
    )