"""Modelos SQLAlchemy: multiempresa con aislamiento estricto por company_id."""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (Boolean, Date, DateTime, Enum, ForeignKey, Index,
                        Integer, JSON, Numeric, String, Text,
                        UniqueConstraint, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class CompanyStatus(str, enum.Enum):
    active = "active"
    suspended = "suspended"
    closed = "closed"


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    rnc: Mapped[str | None] = mapped_column(String(20), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="DOP")
    status: Mapped[CompanyStatus] = mapped_column(
        Enum(CompanyStatus, native_enum=False), default=CompanyStatus.active)
    # Token del enlace público de solicitudes digitales (Fase 8).
    application_token: Mapped[str] = mapped_column(
        String(32), default=new_id, unique=True, nullable=False)
    # Fase 25: perfil/contacto de la empresa (marca de los PDFs y del
    # portal). Nullable: empresas existentes no tienen estos datos hasta
    # que el company_admin los complete en el panel.
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    website: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Fase 25: id del CompanyFile del logo (kind=company_logo); NULL = sin logo.
    logo_asset_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    users: Mapped[list["User"]] = relationship(back_populates="company")


class UserRole(str, enum.Enum):
    superadmin = "superadmin"
    company_admin = "company_admin"
    manager = "manager"
    credit_officer = "credit_officer"
    cashier = "cashier"
    collector = "collector"
    accountant = "accountant"
    auditor = "auditor"
    client = "client"
    investor = "investor"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("email", name="uq_users_email"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    # NULL solo para superadmins globales.
    company_id: Mapped[str | None] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=True, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, native_enum=False), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    company: Mapped[Company | None] = relationship(back_populates="users")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    __table_args__ = (Index("ix_refresh_user", "user_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    # Fase 28 (suplantación): NULL = token propio del usuario. Con valor, el
    # token pertenece a la sesión de suplantación de ESE empresa (user_id es
    # el superadmin). ensure_columns añade la columna a BDs existentes.
    impersonated_company_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Client(Base):
    """Cliente de la empresa. Identidad fiscal RD: cédula (persona física)
    o RNC (persona jurídica). Soft-delete vía is_active."""
    __tablename__ = "clients"
    __table_args__ = (
        UniqueConstraint("company_id", "document_type", "document_number",
                         name="uq_clients_document"),
        Index("ix_clients_company", "company_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    document_type: Mapped[str] = mapped_column(String(10), nullable=False)
    document_number: Mapped[str] = mapped_column(String(40), nullable=False)
    # Persona física (cédula)
    first_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Persona jurídica (RNC)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    @property
    def full_name(self) -> str:
        if self.name:
            return self.name
        return f"{self.first_name or ''} {self.last_name or ''}".strip()

    @property
    def active(self) -> bool:
        return bool(self.is_active)


class Loan(Base):
    """Préstamo: snapshot inmutable de condiciones + estado vivo.

    El JSON ``terms_snapshot`` guarda el contrato financiero firmado
    (LoanTerms serializado vía terms_to_dict); el estado vivo (saldo,
    pagos, mora) se deriva en tiempo de lectura desde el motor, no se
    persiste.
    """

    __tablename__ = "loans"

    id = mapped_column(String(32), primary_key=True, default=new_id)
    company_id = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        index=True, nullable=False)
    client_id = mapped_column(
        String(32), ForeignKey("clients.id", ondelete="RESTRICT"),
        index=True, nullable=False)
    product_name = mapped_column(String(200), nullable=False)
    status = mapped_column(String(32), nullable=False, default="pending")
    terms_snapshot = mapped_column(JSON, nullable=False)
    created_at = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_at = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by = mapped_column(String(32), nullable=True)
    closed_at = mapped_column(DateTime(timezone=True), nullable=True)
    notes = mapped_column(Text, nullable=True)

    client = relationship("Client")

    @property
    def terms(self) -> dict:
        """Alias para esquemas Pydantic (from_attributes busca 'terms')."""
        return self.terms_snapshot


class LoanPayment(Base):
    """Pago aplicado a un préstamo; inmutable tras creado."""

    __tablename__ = "loan_payments"

    id = mapped_column(String(32), primary_key=True, default=new_id)
    company_id = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        index=True, nullable=False)
    loan_id = mapped_column(
        String(32), ForeignKey("loans.id", ondelete="CASCADE"),
        index=True, nullable=False)
    amount = mapped_column(Numeric(18, 2), nullable=False)
    payment_date = mapped_column(Date, nullable=False)
    method = mapped_column(String(32), nullable=False, default="cash")
    is_extraordinary = mapped_column(Boolean, default=False, nullable=False)
    notes = mapped_column(Text, nullable=True)
    created_at = mapped_column(DateTime(timezone=True), default=utcnow)


class CollectionCase(Base):
    """Caso de cobranza sobre un préstamo en mora.

    La mora se deriva del motor (estado vivo), no se persiste; el caso es
    la unidad de trabajo del cobrador: asignación, prioridad, seguimiento
    y resolución. Un préstamo puede tener como máximo UN caso abierto.
    """

    __tablename__ = "collection_cases"
    __table_args__ = (Index("ix_cases_company", "company_id"),
                      Index("ix_cases_loan", "loan_id"),
                      Index("ix_cases_status", "status"))

    id = mapped_column(String(32), primary_key=True, default=new_id)
    company_id = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        index=True, nullable=False)
    loan_id = mapped_column(
        String(32), ForeignKey("loans.id", ondelete="CASCADE"),
        index=True, nullable=False)
    client_id = mapped_column(
        String(32), ForeignKey("clients.id", ondelete="RESTRICT"),
        index=True, nullable=False)
    assigned_to = mapped_column(String(32), nullable=True)
    status = mapped_column(String(32), nullable=False, default="open")
    priority = mapped_column(String(16), nullable=False, default="normal")
    notes = mapped_column(Text, nullable=True)
    promise_to_pay_date = mapped_column(Date, nullable=True)
    created_at = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at = mapped_column(DateTime(timezone=True), default=utcnow,
                               onupdate=utcnow)
    resolved_at = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by = mapped_column(String(32), nullable=True)


class AuditLog(Base):
    """Registro inmutable de auditoría. Solo INSERT (ver SECURITY.md)."""
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_company", "company_id"),
                      Index("ix_audit_actor", "actor_id"),
                      Index("ix_audit_created", "created_at"))

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    entity: Mapped[str | None] = mapped_column(String(60), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _audit_log_immutable(mapper, connection, target):
    """Guard ORM: la auditoría es append-only (Fase 17).

    Solo el INSERT vía ``deps.audit()`` es legítimo. Cualquier
    UPDATE/DELETE sobre ``audit_logs`` es un bug o un intento de
    manipulación y se aborta en tiempo de flush.
    """
    raise RuntimeError("audit_logs es inmutable: UPDATE/DELETE prohibido")


event.listen(AuditLog, "before_update", _audit_log_immutable)
event.listen(AuditLog, "before_delete", _audit_log_immutable)


class LoanApplication(Base):
    """Solicitud digital de préstamo (Fase 8).

    Flujo: público → pendiente → (aprobada | rechazada).
    La aprobación convierte la solicitud en Client + Loan pendiente:
    el snapshot de condiciones se genera en ese momento desde las
    condiciones solicitadas, con las reglas de la empresa.

    El solicitante NO es un User: es una entidad financiera ligada a una
    Company vía application_token (enlace público por empresa).
    """

    __tablename__ = "loan_applications"
    __table_args__ = (Index("ix_apps_company", "company_id"),
                      Index("ix_apps_status", "status"),
                      Index("ix_apps_document", "document_number"))

    id = mapped_column(String(32), primary_key=True, default=new_id)
    company_id = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        index=True, nullable=False)
    status = mapped_column(String(16), nullable=False, default="pending")
    # Identificación del solicitante
    document_type = mapped_column(String(10), nullable=False)  # cedula | rnc
    document_number = mapped_column(String(40), nullable=False)
    first_name = mapped_column(String(100), nullable=True)
    last_name = mapped_column(String(100), nullable=True)
    name = mapped_column(String(200), nullable=True)  # jurídica
    phone = mapped_column(String(30), nullable=True)
    email = mapped_column(String(254), nullable=True)
    # Condiciones financieras solicitadas
    product_name = mapped_column(String(200), nullable=False)
    amount = mapped_column(Numeric(18, 2), nullable=False)
    currency = mapped_column(String(3), nullable=False, default="DOP")
    interest_type = mapped_column(String(20), nullable=False)
    rate_pct = mapped_column(Numeric(18, 6), nullable=False)
    rate_basis = mapped_column(String(20), nullable=False)
    periodicity = mapped_column(String(20), nullable=False)
    installments = mapped_column(Integer, nullable=False)
    method = mapped_column(String(32), nullable=False)
    notes = mapped_column(Text, nullable=True)
    # Fase 3 (Fase 25): garantía opcional elegida por el solicitante. Al
    # aprobar la solicitud se materializa como Collateral (active) y se
    # re-vinculan las fotos subidas desde el portal (CompanyFile).
    collateral_type = mapped_column(String(32), nullable=True)
    collateral_description = mapped_column(Text, nullable=True)
    collateral_value = mapped_column(Numeric(18, 2), nullable=True)
    collateral_reference = mapped_column(String(200), nullable=True)
    created_at = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by = mapped_column(String(32), nullable=True)
    decision_notes = mapped_column(Text, nullable=True)
    loan_id = mapped_column(
        String(32), ForeignKey("loans.id", ondelete="SET NULL"),
        nullable=True)
    # Cliente creado/reutilizado al aprobar (trazabilidad solicitud→cliente).
    client_id = mapped_column(
        String(32), ForeignKey("clients.id", ondelete="SET NULL"),
        nullable=True)

    @property
    def full_name(self) -> str:
        if self.name:
            return self.name
        return f"{self.first_name or ''} {self.last_name or ''}".strip()


class Collateral(Base):
    """Garantía asociada a un préstamo (Fase 9).

    Tipos soportados: vehiculo, inmueble, nomina (deducción por nómina),
    pagare, aval personal y otro. El valor estimado es informativo (no altera
    el motor financiero); el ciclo de vida es active → released|executed.
    """

    __tablename__ = "collaterals"
    __table_args__ = (Index("ix_coll_company", "company_id"),
                      Index("ix_coll_loan", "loan_id"),
                      Index("ix_coll_status", "status"))

    id = mapped_column(String(32), primary_key=True, default=new_id)
    company_id = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        index=True, nullable=False)
    loan_id = mapped_column(
        String(32), ForeignKey("loans.id", ondelete="CASCADE"),
        index=True, nullable=False)
    type = mapped_column(String(32), nullable=False)
    description = mapped_column(Text, nullable=False)
    estimated_value = mapped_column(Numeric(18, 2), nullable=True)
    currency = mapped_column(String(3), nullable=False, default="DOP")
    reference = mapped_column(String(200), nullable=True)  # placa, nº póliza…
    status = mapped_column(String(16), nullable=False, default="active")
    notes = mapped_column(Text, nullable=True)
    created_at = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at = mapped_column(DateTime(timezone=True), default=utcnow,
                               onupdate=utcnow)
    released_at = mapped_column(DateTime(timezone=True), nullable=True)
    released_by = mapped_column(String(32), nullable=True)

class Account(Base):
    """Cuenta del plan contable (Fase 11). Por empresa; códigos únicos.

    Tipos: asset (activo), liability (pasivo), equity (patrimonio),
    income (ingresos), expense (gastos). El libro debe cuadrar por asiento:
    Σ(debe) == Σ(haber) — validado en el servicio, no en BD.
    """

    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_accounts_company_code"),
        Index("ix_accounts_company", "company_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False)
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)


class JournalEntry(Base):
    """Asiento contable (Fase 11). Inmutable tras creado: correcciones se
    hacen con asientos de reverso, nunca editando éste."""

    __tablename__ = "journal_entries"
    __table_args__ = (
        Index("ix_journal_entries_company", "company_id"),
        Index("ix_journal_entries_loan", "loan_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False)
    loan_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("loans.id", ondelete="SET NULL"),
        nullable=True)
    entry_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    # loan_disbursement | payment | manual | reversal
    description: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)

    lines: Mapped[list["JournalLine"]] = relationship(
        back_populates="entry", cascade="all, delete-orphan",
        lazy="selectin")


class JournalLine(Base):
    """Línea de asiento: una cuenta, debe o haber (nunca ambos > 0)."""

    __tablename__ = "journal_lines"
    __table_args__ = (Index("ixJL_entry", "entry_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    entry_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("journal_entries.id", ondelete="CASCADE"),
        nullable=False)
    account_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False)
    debit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    credit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    memo: Mapped[str | None] = mapped_column(Text, nullable=True)

    entry: Mapped[JournalEntry] = relationship(back_populates="lines")


class Investment(Base):
    """Aporte de capital de un inversionista (Fase 12).

    Puede ligarse a un usuario de la empresa (investor_user_id) o ser un
    inversionista externo identificado por nombre (investor_name); el router
    exige exactamente una de las dos vías. Ciclo de vida: active → withdrawn
    (retiro de capital, unidireccional). El rendimiento estimado se deriva en
    lectura (prorrata del ingreso neto por intereses, cuenta 4100) y NO se
    persiste.
    """

    __tablename__ = "investments"
    __table_args__ = (Index("ix_invest_company", "company_id"),
                       Index("ix_invest_status", "status"),
                       Index("ix_invest_user", "investor_user_id"),
                       Index("ix_invest_date", "date"))

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False)
    investor_user_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True)
    investor_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                         default="active")
    # active | withdrawn
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    withdrawn_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    withdrawn_by: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Notification(Base):
    """Notificación in-app dirigida a un usuario específico (Fase 14).

    Se crea vía `app.services.notify` cuando ocurre un evento de negocio
    (solicitud recibida, préstamo aprobado, pago registrado, caso de cobranza
    abierto, retiro de inversión). El canal de email se materializa como fila
    en `EmailMessage` (outbox), nunca como envío SMTP inline.
    """
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user", "user_id"),
        Index("ix_notifications_company", "company_id"),
        Index("ix_notifications_read", "user_id", "read_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # Tipo de evento: application.submitted, loan.approved, payment.registered,
    # collection.case_opened, investment.withdrawn, etc.
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    entity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)


class EmailMessage(Base):
    """Outbox de correo saliente (Fase 14).

    Cada notificación in-app genera además una fila aquí con status="pending".
    Un worker externo (fuera del request cycle) la consume y la marca "sent" o
    "failed". En desarrollo/tests el outbox es el canal funcional: las filas
    son la prueba de que el evento ocurrió. No hay SMTP inline.
    """
    __tablename__ = "email_messages"
    __table_args__ = (
        Index("ix_email_status", "status"),
        Index("ix_email_company", "company_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False)
    to_email: Mapped[str] = mapped_column(String(320), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                         default="pending")
    # pending | sent | failed
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


class CompanyFinancialSettings(Base):
    """Configuración financiera por defecto de la empresa (Fase 24).

    Relación 1:1 con Company. Vive SOLO en el panel proveedor: el cliente
    nunca la ve ni la configura; el simulador del portal y la pre-carga de
    términos de préstamos la consumen como fuente de valores por defecto.
    Los términos de cada préstamo siguen siendo inmutables
    (Loan.terms_snapshot) una vez emitidos.
    """
    __tablename__ = "company_financial_settings"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_fin_settings_company"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False)
    # Método de amortización por defecto
    default_method: Mapped[str] = mapped_column(String(32), nullable=False,
                                                 default="french")
    # french | german | flat_interest_at_maturity | bullet
    default_round_strategy: Mapped[str] = mapped_column(String(16), nullable=False,
                                                         default="half_up")
    # half_up | half_even | down | up
    default_periodicity: Mapped[str] = mapped_column(String(16), nullable=False,
                                                      default="monthly")
    # daily | weekly | biweekly | monthly | quarterly | semiannual | annual
    # Tasa fija anual (%) aplicada en el simulador y pre-cargada en préstamos.
    fixed_rate_pct: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False,
                                                     default=Decimal("0"))
    # Mora: % diario sobre el saldo vencido (0 = sin mora configurada).
    late_fee_daily_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("0"))
    # Gracia en días para cargos morosos (LoanTerms.grace_days).
    grace_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class FileKind(str, enum.Enum):
    """Tipos de archivo adjunto almacenados en disco (Fase 25)."""
    collateral_image = "collateral_image"  # fotos de garantías (Fase 3)
    company_logo = "company_logo"           # logo de la empresa (Fase 25)


class CompanyFile(Base):
    """Metadato de un archivo almacenado en disco local (Fase 25).

    El binario vive en ``settings.upload_dir/<company_id>/<stored_name>``;
    esta tabla guarda el metadato para servirlo solo vía API autenticada con
    aislamiento por empresa (nunca se expone la ruta del disco). Los
    enlaces opcionales ``application_id``/``collateral_id`` permiten
    controlar la propiedad más fina que el aislamiento de empresa (p. ej.
    un cliente del portal solo ve las imágenes de SU préstamo).
    """
    __tablename__ = "company_files"
    __table_args__ = (
        Index("ix_company_files_company_kind", "company_id", "kind"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False)
    kind: Mapped[FileKind] = mapped_column(
        Enum(FileKind, native_enum=False), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    # Nombre aleatorio en disco (inalterable por enumeración de rutas).
    stored_name: Mapped[str] = mapped_column(String(128), nullable=False)
    # Nombre original del archivo (Informativo; se sanea al guardar).
    original_name: Mapped[str | None] = mapped_column(String(254), nullable=True)
    # Enlaces opcionales para control de propiedad fino (Fase 3).
    application_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    collateral_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)


class InviteCode(Base):
    """Código de invitación para auto-registro en el portal cliente (Fase 24).

    Generado con `secrets.token_urlsafe` (inalterable por enumeración); la
    empresa lo crea desde el panel proveedor con usos máximos y caducidad
    opcionales. El registro valida el código en una transacción atómica:
    un código agotado o caducado devuelve 410/403 y nunca crea usuario.
    """
    __tablename__ = "invite_codes"
    __table_args__ = (
        Index("ix_invite_codes_company", "company_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
