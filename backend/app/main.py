"""Factory de la aplicación FastAPI + middleware de rate limiting."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.config import settings
from app.db import engine, SessionLocal
from app.models import Base, User, UserRole
from app.security import hash_password


class RateLimiter:
    """Rate limiting por IP con ventana deslizante (in-memory, monoproceso).

    En producción multi-usuario usar Redis; la interfaz queda aquí para
    poder sustituirlo sin tocar los routers.
    """

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        return True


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
            ip = request.client.host if request.client else "unknown"
            if not limiter.allow(ip):
                return JSONResponse(status_code=429,
                                    content={"detail": "Demasiadas solicitudes"})
        return await call_next(request)

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        """Headers de seguridad en TODA respuesta (Fase 17).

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
        if settings.environment == "production":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains")
        return response

    @app.on_event("startup")
    def _startup() -> None:
        Base.metadata.create_all(engine)
        _seed_superadmin()

    from app.routers import (accounting, applications, audit, auth, clients,
                             collections, collaterals, investments, loans,
                             notifications, pwa, reports, users)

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
    """Crea el superadmin bootstrap si no existe (idempotente)."""
    email = settings.bootstrap_superadmin_email.lower()
    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == email))
        if existing is None:
            db.add(User(email=email,
                        password_hash=hash_password(settings.bootstrap_superadmin_password),
                        full_name="Superadmin", role=UserRole.superadmin,
                        company_id=None, is_active=True))
            db.commit()


app = create_app()