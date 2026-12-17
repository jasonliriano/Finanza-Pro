"""Fase 19: despliegue a producción — SPA servido por el backend + CORS.

El backend sirve el build de Vite (frontend/dist) cuando existe:
- GET / y rutas SPA inexistente → index.html (fallback, React resuelve).
- /assets/* → StaticFiles (nombres con hash de contenido).
- Rutas /api/* desconocidas → 404 JSON (nunca HTML).
- CORS vacío por defecto (despliegue mismo origen); configurable vía
  FP_CORS_ORIGINS. El autodetección del build se puede sobreescribir con
  FP_STATIC_DIR.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
DIST = REPO_ROOT / "frontend" / "dist"

requires_dist = pytest.mark.skipif(
    not (DIST / "index.html").is_file(),
    reason="frontend/dist no compilado (ejecutar npm run build en frontend/)")


@requires_dist
def test_spa_root_serves_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert 'id="root"' in r.text


@requires_dist
def test_spa_fallback_for_client_routes(client):
    r1 = client.get("/clientes")
    r2 = client.get("/apply/tokenABC123")
    assert r1.status_code == 200 and r2.status_code == 200
    assert 'id="root"' in r1.text
    assert r1.text == r2.text


@requires_dist
def test_api_404_stays_json(client):
    """Las rutas de API y los archivos con extensión NO caen en el fallback."""
    r = client.get("/api/ruta-inexistente")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
    assert client.get("/assets/no-existe-hash.js").status_code == 404
    assert client.get("/icono-falso.png").status_code == 404


@requires_dist
def test_assets_served(client):
    assets = sorted((DIST / "assets").iterdir())
    assert assets, "el build debe tener assets con hash"
    for path in assets:
        r = client.get(f"/assets/{path.name}")
        assert r.status_code == 200
        ctype = r.headers["content-type"]
        if path.name.endswith(".js"):
            assert "javascript" in ctype
        else:
            assert "css" in ctype


def test_cors_disabled_by_default(client):
    """Mismo origen por defecto: no se emite Access-Control-Allow-Origin."""
    r = client.get("/api/health",
                   headers={"Origin": "https://otro.ejemplo.com"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers


def test_cors_configurable():
    """FP_CORS_ORIGINS habilita orígenes explícitos (nunca comodín)."""
    original = settings.cors_origins
    try:
        settings.cors_origins = "https://otro.ejemplo.com"
        app = create_app()
        with TestClient(app) as c:
            r = c.get("/api/health",
                      headers={"Origin": "https://otro.ejemplo.com"})
            assert r.status_code == 200
            assert r.headers.get("access-control-allow-origin") == \
                "https://otro.ejemplo.com"
            r = c.get("/api/health",
                      headers={"Origin": "https://malo.ejemplo.com"})
            assert "access-control-allow-origin" not in r.headers
    finally:
        settings.cors_origins = original