"""Factory de la aplicación FastAPI + middleware de rate limiting."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app.config import settings
from app.db import engine, SessionLocal, ensure_columns
from app.deps import client_ip
from app.models import Base, Company, User, UserRole
from app.security import hash_password
from app.services import ledger

# P0.3 (Fase 23): el rate limiter in-memory no puede crecer sin cota. Con
# muchas IPs distintas (o X-Forwarded-For malformado) el dict de claves crecía
# indefinidamente. max_keys acota la memoria; la evicción borra las ventanas
# ya expiradas y, si aún se excede el límite, las más antiguas.
RATE_LIMITER_MAX_KEYS = 10_000

# P0.6 (Fase 23): CSP mínima para el SPA mismo origen (el backend sirve el
# build de Vite: scripts/estilos/fuentes/manifest de 'self'). Se permite
# style-src 'unsafe-inline' porque React inyecta estilos inline en atributos
# (p.ej. barras de progreso). frame-ancestors 'none' refuerza X-Frame-Options.
CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "manifest-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)
PERMISSIONS_POLICY_HEADER = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
)


class RateLimiter:
    """Rate limiting por IP con ventana deslizante (in-memory, monoproceso).

    En producción multi-usuario usar Redis; la interfaz queda aquí para
    poder sustituirlo sin tocar los routers.

    P0.3: acotado en memoria — cuando el número de claves supera max_keys se
    evictan las ventanas ya expiradas y, si aun así se excede, las claves con
    actividad más antigua.
    """

    def __init__(self, per_minute: int, max_keys: int = RATE_LIMITER_MAX_KEYS):
        self.per_minute = per_minute
        self.max_keys = max_keys
        self._hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if not q and len(self._hits) > self.max_keys:
            self._evict(now)
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        return True

    def _evict(self, now: float) -> None:
        """Borra ventanas expiradas; si persiste el exceso, las más viejas."""
        stale = [k for k, q in self._hits.items() if not q or now - q[-1] > 60]
        for k in stale:
            del self._hits[k]
        excess = len(self._hits) - self.max_keys
        if excess > 0:
            by_age = sorted(self._hits.items(), key=lambda kv: kv[1][-1] if kv[1] else 0)
            for k, _ in by_age[:excess]:
                del self._hits[k]


limiter = RateLimiter(settings.rate_limit_per_minute)


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name, version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",")
                       if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.method != "OPTIONS":
            if not limiter.allow(client_ip(request)):
                return JSONResponse(status_code=429,
                                    content={"detail": "Demasiadas solicitudes"})
        return await call_next(request)

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        """Headers de seguridad en TODA respuesta (Fase 17 / P0.6).

        Starlette inserta cada middleware en la posición 0 de la pila, así
        que el definido ÚLTIMO queda como capa MÁS EXTERIOR: este cubre
        también las respuestas 429 generadas por el rate limiting interno.
        HSTS solo en production (se lee en cada request para poder mutar
        settings en tests).
        """
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy",
                                   "strict-origin-when-cross-origin")
        response.headers.setdefault("Content-Security-Policy", CSP_HEADER)
        response.headers.setdefault("Permissions-Policy",
                                   PERMISSIONS_POLICY_HEADER)
        if settings.environment == "production":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains")
        return response

    @app.on_event("startup")
    def _startup() -> None:
        Base.metadata.create_all(engine)
        ensure_columns(engine)  # ALTER idempotente para BDs existentes (Fase 25)
        _seed_superadmin()
        _backfill_charts()

    from app.routers import (accounting, applications, audit, auth,
                             clients, collections, collaterals,
                             company, files, financial_settings,
                             investments, loans, notifications, portal,
                             pwa, reports, users)

    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(users.super_router)
    app.include_router(clients.router)
    app.include_router(loans.router)
    app.include_router(collections.router)
    app.include_router(applications.router)
    app.include_router(collaterals.router)
    app.include_router(accounting.router)
    app.include_router(investments.router)
    app.include_router(audit.router)
    app.include_router(reports.router)
    app.include_router(notifications.router)
    app.include_router(financial_settings.router)
    app.include_router(company.router)
    app.include_router(files.router)
    app.include_router(portal.router)
    app.include_router(pwa.router)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "app": settings.app_name, "env": settings.environment}

    _mount_frontend(app)

    return app


def _resolve_static_dir() -> Path | None:
    """Directorio del build del frontend (debe contener index.html).

    FP_STATIC_DIR explícito tiene prioridad; si está vacío se autodetecta
    <repo>/frontend/dist (parents[2] de app/main.py). Si no existe, el
    backend queda solo-API (comportamiento histórico).
    """
    candidates: list[Path] = []
    if settings.static_dir:
        candidates.append(Path(settings.static_dir))
    candidates.append(Path(__file__).resolve().parents[2] / "frontend" / "dist")
    for cand in candidates:
        if (cand / "index.html").is_file():
            return cand
    return None


def _mount_frontend(app: FastAPI) -> None:
    """Fase 19: sirve el SPA compilado desde el backend (mismo origen).

    - /assets montado con StaticFiles (nombres con hash de contenido).
    - Fallback SPA: cualquier GET no-/api sin extensión de archivo devuelve
      index.html (el router de React resuelve la ruta); las rutas /api/*
      desconocidas siguen devolviendo 404 JSON. Las rutas PWA (/sw.js,
      /manifest.webmanifest, /icons/*) están registradas antes y ganan.
    """
    static_dir = _resolve_static_dir()
    if static_dir is None:
        return

    assets = static_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    index_html = static_dir / "index.html"

    @app.api_route("/{full_path:path}",
                   methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE",
                            "OPTIONS"],
                   include_in_schema=False)
    def spa_fallback(full_path: str, request: Request) -> Response:
        last = full_path.rsplit("/", 1)[-1]
        if (full_path.startswith("api/") or "." in last
                or request.method not in ("GET", "HEAD")):
            # Las rutas de API desconocidas mantienen el 404 JSON estándar
            # (para CUALQUIER método, como antes del fallback SPA); las
            # peticiones a archivos inexistentes (.js/.png/...) también.
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="No encontrado")
        return FileResponse(str(index_html))


def _seed_superadmin() -> None:
    """Crea el superadmin bootstrap si no existe (idempotente).

    Fase 24: además desactiva la cuenta legacy ``superadmin@finanza.pro``
    cuando el bootstrap configurado es distinto y ya existe al menos otro
    superadmin activo. La salvaguarda anti lockout evita desactivar la
    única cuenta superadmin de un despliegue que la usa a propósito.
    """
    email = settings.bootstrap_superadmin_email.lower()
    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == email))
        if existing is None:
            db.add(User(email=email,
                        password_hash=hash_password(settings.bootstrap_superadmin_password),
                        full_name="Superadmin", role=UserRole.superadmin,
                        company_id=None, is_active=True))
            db.commit()
        _deactivate_legacy_superadmin(db, email)


# Cuenta superadmin usada como default hasta la Fase 24. Se desactiva al
# arrancar SOLO si el bootstrap configurado es distinto y hay otro superadmin
# activo (ver _deactivate_legacy_superadmin).
LEGACY_BOOTSTRAP_EMAIL = "superadmin@finanza.pro"


def _deactivate_legacy_superadmin(db, current_email: str) -> None:
    """Fase 24: desactiva superadmin@finanza.pro con salvaguarda anti lockout."""
    if current_email == LEGACY_BOOTSTRAP_EMAIL:
        # El despliegue usa explícitamente la cuenta legacy: no tocarla.
        return
    legacy = db.scalar(select(User).where(
        User.email == LEGACY_BOOTSTRAP_EMAIL,
        User.role == UserRole.superadmin))
    if legacy is None or not legacy.is_active:
        return
    other_active = db.scalar(select(func.count()).select_from(User).where(
        User.role == UserRole.superadmin,
        User.is_active.is_(True),
        User.email != LEGACY_BOOTSTRAP_EMAIL))
    if other_active:
        legacy.is_active = False
        db.commit()


def _backfill_charts() -> None:
    """Fase 23: el plan contable se siembra al crear la empresa (no en GET).

    Este backfill respalda empresas preexistentes de despliegues anteriores
    (p. ej. el NAS con datos de fases previas). Idempotente: ``ensure_chart``
    sale temprano si la empresa ya tiene cuentas.
    """
    with SessionLocal() as db:
        for cid in db.scalars(select(Company.id)):
            ledger.ensure_chart(db, cid)
        db.commit()


app = create_app()