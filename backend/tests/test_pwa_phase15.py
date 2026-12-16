"""Fase 15 — PWA: manifest web, service worker e íconos generados.

Verifica el contrato PWA que el futuro frontend consumirá:
- /manifest.webmanifest (application/manifest+json) con la paleta fija.
- /sw.js (application/javascript, Cache-Control: no-cache).
- /icons/*.png generados con Pillow (dimensiones y zona segura maskable).
- Las rutas PWA quedan fuera del prefijo /api/ → no cuentan contra el
  rate limiting de la API.
"""
from __future__ import annotations

import io
import json

import pytest

import app.main as main_mod
from app.routers.pwa import BRAND_DARK, BG_LIGHT


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def _manifest(client) -> dict:
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].split(";")[0].strip() == \
        "application/manifest+json"
    return r.json()


def test_manifest_structure(client):
    m = _manifest(client)
    assert m["name"] == "Finanza Pro"
    assert m["short_name"] == "Finanza"
    assert m["display"] == "standalone"
    assert m["start_url"] == "/"
    assert m["scope"] == "/"
    assert m["lang"] == "es"
    # Paleta fija del proyecto: marca oscura + fondo claro.
    assert m["theme_color"] == BRAND_DARK == "#10243A"
    assert m["background_color"] == BG_LIGHT == "#F5F7FA"
    assert len(m["icons"]) >= 3
    purposes = {i["purpose"] for i in m["icons"]}
    assert "any" in purposes and "maskable" in purposes
    for icon in m["icons"]:
        assert icon["type"] == "image/png"
        w, h = icon["sizes"].split("x")
        assert w == h


def test_manifest_icons_resolve(client):
    m = _manifest(client)
    for icon in m["icons"]:
        r = client.get(icon["src"])
        assert r.status_code == 200, icon["src"]
        assert r.headers["content-type"].split(";")[0].strip() == "image/png"
        assert r.content[:4] == b"\x89PNG"
        assert r.headers["cache-control"] == "public, max-age=604800"


def test_manifest_cache_control(client):
    r = client.get("/manifest.webmanifest")
    assert r.headers["cache-control"] == "public, max-age=3600"


def test_unknown_icon_404(client):
    r = client.get("/icons/nope.png")
    assert r.status_code == 404


def test_icons_deterministic_and_cached(client):
    """Dos peticiones del mismo ícono devuelven bytes idénticos."""
    a = client.get("/icons/icon-512.png").content
    b = client.get("/icons/icon-512.png").content
    assert a == b


# ---------------------------------------------------------------------------
# Íconos generados (Pillow)
# ---------------------------------------------------------------------------

def _png(size_expected: int, client, name: str):
    from PIL import Image
    r = client.get(f"/icons/{name}")
    assert r.status_code == 200
    img = Image.open(io.BytesIO(r.content))
    img.load()
    assert img.size == (size_expected, size_expected)
    return img


def test_icon_dimensions(client):
    _png(192, client, "icon-192.png")
    _png(512, client, "icon-512.png")
    _png(512, client, "icon-maskable-512.png")


def test_maskable_is_full_bleed_and_any_is_rounded(client):
    """maskable debe ser cuadrado completo (sin esquinas transparentes);
    el propósito 'any' usa esquinas redondeadas (fondo transparente)."""
    mask = _png(512, client, "icon-maskable-512.png")
    assert mask.mode == "RGBA"
    # Esquina superior izquierda opuesta al fondo de marca.
    assert mask.getpixel((0, 0))[3] == 255

    any_icon = _png(512, client, "icon-512.png")
    assert any_icon.mode == "RGBA"
    # Esquina redondeada → transparente.
    assert any_icon.getpixel((0, 0))[3] == 0


def test_icon_has_brand_green_bars(client):
    """El glifo contiene el verde de marca #10B981 (barras ascendentes)."""
    img = _png(192, client, "icon-192.png")
    pixels = set(img.convert("RGBA").getdata())
    assert (0x10, 0xB9, 0x81, 255) in pixels
    assert (0x10, 0x24, 0x3A, 255) in pixels


# ---------------------------------------------------------------------------
# Service worker
# ---------------------------------------------------------------------------

def test_sw_served_as_js_no_cache(client):
    r = client.get("/sw.js")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].split(";")[0].strip() == \
        "application/javascript"
    # El SW debe revalidarse siempre: los navegadores exigen no-cache.
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["service-worker-allowed"] == "/"
    body = r.text
    assert 'addEventListener("install"' in body
    assert 'addEventListener("activate"' in body
    assert 'addEventListener("fetch"' in body
    assert "caches.keys()" in body  # limpieza de cachés viejas


def test_sw_precaches_pwa_shell(client):
    body = client.get("/sw.js").text
    assert "/manifest.webmanifest" in body
    assert "/icons/icon-192.png" in body
    assert "/icons/icon-512.png" in body


def test_sw_never_caches_auth(client):
    body = client.get("/sw.js").text
    assert "/api/auth/" in body
    # El guard de auth debe quedar antes que el manejo de /api/ genérico.
    assert body.index("/api/auth/") < body.index('startsWith("/api/")')


def test_sw_offline_fallback(client):
    body = client.get("/sw.js").text
    assert "offlineResponse" in body
    assert "Sin conexión" in body


# ---------------------------------------------------------------------------
# Integración con el resto del pipeline
# ---------------------------------------------------------------------------

def test_pwa_paths_bypass_api_rate_limit(client):
    """Las rutas PWA viven fuera de /api/: el rate limiting de la API
    no las afecta (el shell PWA debe seguir servible bajo saturación)."""
    original = main_mod.limiter.per_minute
    main_mod.limiter._hits.clear()
    try:
        main_mod.limiter.per_minute = 3
        codes = [client.get("/api/health").status_code for _ in range(5)]
        assert 429 in codes  # la API sí se satura
        # PWA sigue disponible.
        assert client.get("/manifest.webmanifest").status_code == 200
        assert client.get("/sw.js").status_code == 200
        assert client.get("/icons/icon-192.png").status_code == 200
    finally:
        main_mod.limiter.per_minute = original
        main_mod.limiter._hits.clear()


def test_security_headers_on_pwa_responses(client):
    """El middleware de seguridad cubre también las rutas PWA."""
    for path in ("/manifest.webmanifest", "/sw.js"):
        r = client.get(path)
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert r.headers.get("x-frame-options") == "DENY"