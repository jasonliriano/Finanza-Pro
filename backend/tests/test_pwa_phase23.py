"""Fase 23 (P1) — contrato del service worker tras la actualización.

El SW se sirve desde el backend (fuente única de verdad). Estos tests
fijan las garantías nuevas de Fase 23 que el frontend consume:

- Caché versionada (finanza-pro-v2): el activate del propio SW borra las
  cachés anteriores, así que el bump de versión es la vía de upgrade.
- Precache del shell SPA ("/") además de manifest e íconos.
- Navegaciones: network-first con respaldo al shell cacheado.
- Mensaje "fp:clear-api-cache": purga solo entradas /api/* (lo envía el
  frontend al cerrar sesión — sin fuga entre cuentas).
- El guard de /api/auth/ sigue antes que el manejo genérico de /api/.
"""
from __future__ import annotations

from app.routers.pwa import SW_JS


def _sw() -> str:
    return SW_JS


def test_sw_cache_version_bumped():
    body = _sw()
    assert '"finanza-pro-v2"' in body
    # El activate sigue podando cachés obsoletas (mecanismo de upgrade).
    assert "caches.keys()" in body


def test_sw_precaches_spa_shell():
    body = _sw()
    # El shell del SPA ("/") entra en el precache del install.
    assert '"/"' in body
    assert "/manifest.webmanifest" in body
    assert "/icons/icon-192.png" in body
    assert "/icons/icon-512.png" in body


def test_sw_handles_navigation_requests():
    body = _sw()
    assert 'req.mode === "navigate"' in body
    # Sin red, la navegación cae al shell cacheado ("/").
    assert 'caches.match("/")' in body


def test_sw_api_cache_only_stores_ok_responses():
    body = _sw()
    # Solo se cachean respuestas OK (antes se guardaba cualquier estado).
    assert "if (resp.ok)" in body


def test_sw_clear_api_cache_message_handler():
    body = _sw()
    assert 'addEventListener("message"' in body
    assert "fp:clear-api-cache" in body
    # La purga filtrar por pathname /api/ y borrar solo esas entradas.
    assert 'pathname.startsWith("/api/")' in body
    assert "cache.delete(k)" in body


def test_sw_auth_guard_before_generic_api():
    """El guard de /api/auth/ debe quedar antes del manejo /api/ genérico
    (mismo contrato que fijó la Fase 15)."""
    body = _sw()
    assert body.index("/api/auth/") < body.index('startsWith("/api/")')


def test_sw_offline_fallback_kept():
    body = _sw()
    assert "offlineResponse" in body
    assert "Sin conexión" in body