"""Capa de base de datos SQLAlchemy 2.0 (tipado Mapped)."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


def _make_engine(url: str) -> Engine:
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(url, echo=settings.echo_sql, connect_args=connect_args,
                           future=True)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _rec):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    return engine


engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False,
                             expire_on_commit=False, future=True)


@contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db():
    """Dependencia FastAPI: sesión por request (commit al terminar)."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ensure_columns(engine: Engine) -> None:
    """ALTER idempotente para columnas nuevas en tablas existentes (Fase 25).

    El proyecto no usa Alembic: ``Base.metadata.create_all`` crea tablas
    nuevas pero NO añade columnas a tablas ya existentes (BD de desarrollo
    con esquema antiguo). Este helper compara el metadata de los modelos
    contra el esquema real y ejecuta ``ALTER TABLE ... ADD COLUMN`` para
    cada columna faltante. Todas las columnas nuevas de los modelos son
    NULLable o tienen default en Python, de modo que el ALTER nunca viola
    filas existentes. Idempotente: se puede llamar en cada arranque.
    """
    from app.models import Base  # import local: evita ciclos de importación

    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue  # create_all la creará completa
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                coltype = col.type.compile(engine.dialect)
                conn.execute(text(
                    f"ALTER TABLE {table.name} ADD COLUMN "
                    f"{col.name} {coltype}"))