"""Portal del cliente (Fase 24): rutas bajo ``/api/portal`` — puerto :3001.

Superficie pública/autenticada del prestatario:

- ``POST /api/portal/register``: auto-registro con código de invitación
  (público; el código lo genera la empresa en el panel proveedor).
- ``POST /api/portal/applications``: solicitud de préstamo autenticada.
- ``GET /api/portal/my-loans`` (+ detalle y pagos): solo datos del cliente.
- ``GET /api/portal/summary``: resumen agregado del cliente (Fase 4).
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

from fastapi import (APIRouter, Depends, File, HTTPException, Query,
                     Request, Response, UploadFile, status)
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.config import settings
from app.db import get_db
from app.engine import (LineStatus, LoanTerms, build_schedule,
                        quantize_money, terms_to_dict)
from app.rbac import Permission
from app.services import notify
from app.services import files as files_svc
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

    # El producto ya no lo elige el cliente: el servidor deriva el valor.
    product = schemas.resolve_product_name(body.product_name)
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
        product_name=product,
        amount=Decimal(body.amount),
        currency=company.currency,  # nunca confiar en el cliente
        interest_type=rate["interest_type"],
        rate_pct=settings_.fixed_rate_pct,
        rate_basis=rate["rate_basis"],
        periodicity=rate["periodicity"],
        installments=body.installments,
        method=rate["method"],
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
    deps.audit(db, user, "application.submitted",
               entity="loan_application", entity_id=app_.id,
               detail=f"{body.document_type}:{body.document_number}",
               ip_address=request.client.host if request.client else None)
    notify.notify_roles(db, cid, notify.CREDIT_ROLES,
                        "application.submitted",
                        "Nueva solicitud de préstamo (portal)",
                        f"El cliente {body.document_number} pidió "
                        f"{product} por {body.amount}.",
                        entity="loan_application", entity_id=app_.id)
    return schemas.ApplicationOut.model_validate(app_)


# ---------------------------------------------------------------------------
# Fotos de garantía del portal (Fase 25): el cliente sube hasta
# ``settings.max_collateral_images`` imágenes como respaldo documental de SU
# solicitud (propiedad derivada del email).
# ---------------------------------------------------------------------------


def _owned_application(db: Session, user: models.User,
                       application_id: str) -> models.LoanApplication:
    """Solicitud propia del usuario autenticado.

    La propiedad se deriva del email (el portal fuerza
    ``application.email = user.email`` al aplicar) + aislamiento por
    empresa; cross-company o solicitud ajena → 404 (no se confirma la
    existencia, mismo patrón de aislamiento que el resto del portal).
    """
    app_ = db.scalar(
        select(models.LoanApplication).where(
            models.LoanApplication.id == application_id,
            models.LoanApplication.company_id == user.company_id,
            models.LoanApplication.email == user.email,
        )
    )
    if app_ is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Solicitud no encontrada")
    return app_


@router.get("/applications/{application_id}/collateral-images",
            response_model=list[schemas.FileMetaOut])
def portal_list_collateral_images(application_id: str,
                                   db: Session = Depends(get_db),
                                   user: models.User = Depends(
                                       deps.require_permission(
                                           Permission.portal_read))):
    """Lista las fotos que el cliente subió para su propia solicitud."""
    app_ = _owned_application(db, user, application_id)
    rows = db.scalars(
        select(models.CompanyFile).where(
            models.CompanyFile.company_id == app_.company_id,
            models.CompanyFile.kind == models.FileKind.collateral_image,
            models.CompanyFile.application_id == app_.id,
        ).order_by(models.CompanyFile.created_at)
    ).all()
    return list(rows)


@router.post("/applications/{application_id}/collateral-images",
             response_model=list[schemas.FileMetaOut],
             status_code=status.HTTP_201_CREATED)
async def portal_upload_collateral_images(
        application_id: str, request: Request,
        files: list[UploadFile] = File(...),
        db: Session = Depends(get_db),
        user: models.User = Depends(
            deps.require_permission(Permission.portal_write))):
    """Sube hasta ``settings.max_collateral_images`` fotos como respaldo de
    la garantía de la solicitud.

    Validación (vacía/tamaño/MIME + magic bytes) en ``services.files``
    (400/413/415). Las imágenes quedan ligadas a la solicitud
    (``application_id``); si ya fue aprobada y tiene garantía activa, se
    ligan de inmediato a ella (sino se re-vinculan al aprobar).
    """
    deps._assert_company_active(db, user)
    app_ = _owned_application(db, user, application_id)
    uploaded = [f for f in files if f is not None]
    if len(uploaded) > settings.max_collateral_images:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Máximo {settings.max_collateral_images} imágenes por solicitud")

    # Si la solicitud ya fue aprobada, enlazar las fotos a la garantía
    # activa del préstamo resultante (si existe).
    collateral_id: str | None = None
    if app_.status == "approved" and app_.loan_id:
        col = db.scalar(
            select(models.Collateral).where(
                models.Collateral.loan_id == app_.loan_id,
                models.Collateral.company_id == app_.company_id,
                models.Collateral.status == "active",
            ).order_by(models.Collateral.created_at.desc()).limit(1)
        )
        collateral_id = col.id if col is not None else None

    saved = []
    ip = request.client.host if request.client else None
    for f in uploaded:
        content = await f.read()
        asset = files_svc.save_image(
            db, company_id=app_.company_id,
            kind=models.FileKind.collateral_image,
            filename=f.filename, content=content,
            content_type=f.content_type,
            application_id=app_.id, collateral_id=collateral_id)
        saved.append(asset)
    deps.audit(db, user, "application.collateral_images_upload",
               entity="loan_application", entity_id=app_.id,
               detail=f"{len(saved)} imagenes", ip_address=ip)
    db.flush()
    return saved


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


@router.get("/summary", response_model=schemas.PortalSummaryOut)
def portal_summary(db: Session = Depends(get_db),
                   user: models.User = Depends(
                       deps.require_permission(Permission.portal_read))):
    """Resumen agregado del portal cliente (Fase 4): escala personal.

    Recorre una vez los préstamos derivados del email del usuario y
    reconstruye cada uno con ``rebuild_view`` (fuente única de verdad del
    motor). Los agregados de saldo/mora/próximo vencimiento solo cuentan
    préstamos EN CURSO (estado persistido active/overdue): un préstamo
    "pending" aún no se ha desembolsado y el cliente no puede pagarlo.
    ``total_paid`` suma todos los préstamos propios (a futuro-proof). El
    dinero viaja como string (nunca float); el desempate del próximo
    vencimiento es determinista: (due_date, loan_id, número de línea).
    """
    currency = ""
    if user.company_id:
        company = db.get(models.Company, user.company_id)
        if company:
            currency = company.currency
    loans = db.scalars(_owned_loan_stmt(user)).all()
    total_balance = Decimal("0")
    total_overdue = Decimal("0")
    total_paid = Decimal("0")
    active_loans = 0
    best: tuple = None  # (due_date, loan_id, n_line, line) del impago mínimo
    for loan in loans:
        view = rebuild_view(db, loan)
        total_paid += view.total_paid
        if loan.status not in ("active", "overdue"):
            continue
        active_loans += 1
        total_balance += view.current_balance
        total_overdue += view.overdue_amount
        for line in view.schedule.lines:
            if line.status is LineStatus.PAID:
                continue
            key = (line.due_date, loan.id, line.number)
            if best is None or key < (best[0], best[1], best[2]):
                best = key + (line,)
    next_payment = None
    if best is not None:
        line = best[3]
        next_payment = schemas.PortalNextPaymentOut(
            loan_id=best[1], due_date=line.due_date,
            amount=str(quantize_money(line.unpaid_interest
                                      + line.unpaid_principal)))
    return schemas.PortalSummaryOut(
        currency=currency,
        total_loans=len(loans),
        active_loans=active_loans,
        total_balance=str(quantize_money(total_balance)),
        total_overdue=str(quantize_money(total_overdue)),
        total_paid=str(quantize_money(total_paid)),
        next_payment=next_payment,
    )


@router.get("/my-loans", response_model=list[schemas.PortalLoanSummaryOut])
def portal_my_loans(response: Response,
                    limit: int = Query(default=50, ge=1, le=200),
                    offset: int = Query(default=0, ge=0),
                    status_filter: str | None = Query(default=None,
                                                      alias="status"),
                    db: Session = Depends(get_db),
                    user: models.User = Depends(
                        deps.require_permission(Permission.portal_read))):
    """Préstamos del cliente autenticado (solo datos propios).

    Visibles cuando existe una solicitud ligada a su email (vía portal o vía
    formulario público con el mismo email) ya decidida y convertida en
    préstamo. Paginado con header ``X-Total-Count`` (Fase 23). Filtro opcional
    ``status`` (Fase 26), igual que el listado del panel proveedor.
    """
    company = db.get(models.Company, user.company_id) \
        if user.company_id else None
    currency = company.currency if company else ""
    stmt = _owned_loan_stmt(user)
    if status_filter:
        stmt = stmt.where(models.Loan.status == status_filter)
    stmt = stmt.order_by(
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


@router.get("/my-loans/{loan_id}/payments",
            response_model=list[schemas.PaymentOut])
def portal_my_loan_payments(loan_id: str,
                            db: Session = Depends(get_db),
                            user: models.User = Depends(
                                deps.require_permission(
                                    Permission.portal_read))):
    """Pagos registrados de un préstamo propio (Fase 4), en orden de
    aplicación: (payment_date, id) — el mismo orden con el que el motor
    imputa pagos, de modo que la tabla cuadra con el detalle del préstamo.

    Préstamo ajeno o cross-company → 404 (patrón de aislamiento).
    """
    loan = db.scalar(_owned_loan_stmt(user).where(
        models.Loan.id == loan_id))
    if loan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Préstamo no encontrado")
    rows = db.scalars(
        select(models.LoanPayment).where(
            models.LoanPayment.company_id == user.company_id,
            models.LoanPayment.loan_id == loan_id,
        ).order_by(models.LoanPayment.payment_date,
                    models.LoanPayment.id)
    ).all()
    return list(rows)


@router.get("/my-loans/{loan_id}/collateral-images",
            response_model=list[schemas.FileMetaOut])
def portal_my_loan_collateral_images(loan_id: str,
                                     db: Session = Depends(get_db),
                                     user: models.User = Depends(
                                         deps.require_permission(
                                             Permission.portal_read))):
    """Fotos de garantía del préstamo propio (las subió el cliente a su
    solicitud). Préstamo ajeno o cross-company → 404 (mismo patrón de
    aislamiento). El binario se sirve vía ``GET /api/files/{asset_id}``.
    """
    loan = db.scalar(_owned_loan_stmt(user).where(
        models.Loan.id == loan_id))
    if loan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Préstamo no encontrado")
    app_ids = db.scalars(
        select(models.LoanApplication.id).where(
            models.LoanApplication.loan_id == loan_id,
            models.LoanApplication.email == user.email,
            models.LoanApplication.company_id == user.company_id,
        )
    ).all()
    if not app_ids:
        return []
    rows = db.scalars(
        select(models.CompanyFile).where(
            models.CompanyFile.company_id == user.company_id,
            models.CompanyFile.kind == models.FileKind.collateral_image,
            models.CompanyFile.application_id.in_(app_ids),
        ).order_by(models.CompanyFile.created_at)
    ).all()
    return list(rows)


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

# ---------------------------------------------------------------------------
# Fase 5: documentos informativos de marca para el cliente (PDF). RBAC:
# portal_read (solo el rol client lo tiene; superadmin pasa vía '*'). La
# propiedad se deriva con _owned_loan_stmt (email + company); ajeno → 404
# "Préstamo no encontrado" (sin fuga de existencia).
# ---------------------------------------------------------------------------


def _pdf_attachment(pdf: bytes, filename: str) -> Response:
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _owned_loan_or_404(db: Session, user: models.User,
                       loan_id: str) -> models.Loan:
    loan = db.scalar(_owned_loan_stmt(user).where(
        models.Loan.id == loan_id))
    if loan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Préstamo no encontrado")
    return loan


@router.get("/my-loans/{loan_id}/certificate.pdf")
def portal_loan_certificate_pdf(loan_id: str, db: Session = Depends(get_db),
                                user: models.User = Depends(
                                    deps.require_permission(
                                        Permission.portal_read))):
    """Certificado de préstamo del cliente (Fase 5)."""
    from app.services.documents_pdf import build_certificate_pdf

    loan = _owned_loan_or_404(db, user, loan_id)
    company = db.get(models.Company, user.company_id)
    view = rebuild_view(db, loan)
    pdf = build_certificate_pdf(
        company=company, client=loan.client, loan=loan, view=view,
        logo_bytes=files_svc.logo_bytes_for(db, company))
    return _pdf_attachment(pdf, f"certificado-{loan.id}.pdf")


@router.get("/my-loans/{loan_id}/payments/{payment_id}/receipt.pdf")
def portal_payment_receipt_pdf(loan_id: str, payment_id: str,
                               db: Session = Depends(get_db),
                               user: models.User = Depends(
                                   deps.require_permission(
                                       Permission.portal_read))):
    """Recibo de un pago del préstamo propio (Fase 5)."""
    from app.services.documents_pdf import build_receipt_pdf

    loan = _owned_loan_or_404(db, user, loan_id)
    company = db.get(models.Company, user.company_id)
    payment = db.scalar(
        select(models.LoanPayment).where(
            models.LoanPayment.id == payment_id,
            models.LoanPayment.loan_id == loan.id,
            models.LoanPayment.company_id == user.company_id,
        )
    )
    if payment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pago no encontrado")
    pdf = build_receipt_pdf(
        company=company, client=loan.client, loan=loan, payment=payment,
        logo_bytes=files_svc.logo_bytes_for(db, company))
    return _pdf_attachment(pdf, f"recibo-{payment.id}.pdf")


@router.get("/my-loans/{loan_id}/balance-letter.pdf")
def portal_balance_letter_pdf(loan_id: str, db: Session = Depends(get_db),
                              user: models.User = Depends(
                                  deps.require_permission(
                                      Permission.portal_read))):
    """Carta de saldo del préstamo propio (Fase 5)."""
    from app.services.documents_pdf import build_balance_letter_pdf

    loan = _owned_loan_or_404(db, user, loan_id)
    company = db.get(models.Company, user.company_id)
    view = rebuild_view(db, loan)
    pdf = build_balance_letter_pdf(
        company=company, client=loan.client, loan=loan, view=view,
        logo_bytes=files_svc.logo_bytes_for(db, company))
    return _pdf_attachment(pdf, f"carta-saldo-{loan.id}.pdf")
