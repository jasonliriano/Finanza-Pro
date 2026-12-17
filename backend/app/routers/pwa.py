"""Fase 15 — PWA: manifest web, service worker e íconos generados.

La infraestructura PWA se sirve desde el backend (fuente única de verdad):
el frontend Vite registrará ``/sw.js`` y enlazará ``/manifest.webmanifest``.
Los íconos PNG se generan con Pillow en memoria y se cachean a nivel de módu
lo (sin binarios en el repositorio).

Decisiones:
- Las rutas PWA viven FUERA del prefijo ``/api/``: el rate limiting solo
  aplica a ``/api/*`` (ver main.py), así que el shell PWA sigue disponible
  aunque el cliente sature el límite de la API.
- El service worker se sirve SIEMPRE con ``Cache-Control: no-cache``:
  los navegadores deben revalidar el script del SW en cada arranque
  (requisito para que las actualizaciones del SW se propaguen).
- El manifest usa la paleta fija del proyecto: theme_color #10243A
  (marca oscura) y background_color #F5F7FA.

Fase 23 (P1): el SW precachea el shell del SPA ("/") para arranque
offline, sirve las navegaciones con network-first + respaldo al shell
cacheado, y acepta el mensaje "fp:clear-api-cache" que el frontend
envía al cerrar sesión para purgar las respuestas /api/* cacheadas
(sin fuga de datos entre cuentas del mismo navegador).
"""
from __future__ import annotations

import io
import json

from fastapi import APIRouter, HTTPException, Response

router = APIRouter(tags=["pwa"])

# Paleta fija del proyecto (docs/DEVELOPMENT_PROGRESS.md).
BRAND_DARK = "#10243A"
BRAND_GREEN = "#10B981"
BG_LIGHT = "#F5F7FA"

SW_JS = """// FINANZA PRO — Service worker (Fase 15; Fase 23: shell SPA + purga por cuenta)
// Estrategia:
//  - Precache del shell SPA ("/") + manifest + íconos: arranque offline.
//  - Navegaciones del SPA: network-first; sin red → shell cacheado (la
//    app arranca offline con los assets ya cacheados de la última visita).
//  - API GET: network-first; solo respuestas OK se guardan para offline.
//    Las rutas de autenticación NUNCA se cachean (sin credenciales en caché).
//  - Estáticos con hash de contenido: cache-first (inmutables).
//  - Al cerrar sesión el frontend envía "fp:clear-api-cache": se purgan las
//    respuestas /api/* para que no queden datos de una cuenta en otra.
const CACHE = "finanza-pro-v2";
const PRECACHE = [
  "/",
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
];

const OFFLINE_HTML = `<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Finanza Pro — Sin conexión</title>
<style>
  body{margin:0;min-height:100vh;display:flex;align-items:center;
       justify-content:center;background:#F5F7FA;color:#1E293B;
       font-family:system-ui,-apple-system,sans-serif}
  .card{background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;
        padding:2rem;max-width:24rem;text-align:center}
  h1{color:#10243A;font-size:1.25rem;margin:0 0 .5rem}
  p{color:#64748B;margin:0 0 1rem}
  button{background:#2563EB;color:#FFFFFF;border:0;border-radius:8px;
         padding:.6rem 1.2rem;font-size:1rem;cursor:pointer}
</style></head>
<body><div class="card">
  <h1>Sin conexión</h1>
  <p>No hay disponibilidad de red. Los datos guardados seguirán visibles
     al volver la conexión.</p>
  <button onclick="location.reload()">Reintentar</button>
</div></body></html>`;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(PRECACHE))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);

  // Autenticación nunca se cachea ni se sirve desde caché.
  if (url.pathname.startsWith("/api/auth/")) return;

  if (req.mode === "navigate") {
    // Navegación del SPA: network-first; sin red, el shell cacheado.
    event.respondWith(
      fetch(req)
        .then((resp) => {
          const copy = resp.clone();
          caches.open(CACHE).then((cache) => cache.put("/", copy));
          return resp;
        })
        .catch(() => caches.match("/")
          .then((shell) => shell || offlineResponse()))
    );
    return;
  }

  if (url.pathname.startsWith("/api/")) {
    // API GET: network-first; guarda solo respuestas OK para offline.
    event.respondWith(
      fetch(req)
        .then((resp) => {
          if (resp.ok) {
            const copy = resp.clone();
            caches.open(CACHE).then((cache) => cache.put(req, copy));
          }
          return resp;
        })
        .catch(() => caches.match(req)
          .then((cached) => cached || offlineResponse()))
    );
    return;
  }

  // Estáticos (assets con hash de contenido): cache-first.
  event.respondWith(
    caches.match(req)
      .then((cached) => cached || fetch(req)
        .catch(() => offlineResponse()))
  );
});

// El frontend pide la purga de la caché de API al cerrar sesión / perder la
// sesión (ver frontend/src/pwa.ts). Solo se borran entradas /api/*: el
// precache del shell (manifest, íconos, "/") se conserva.
self.addEventListener("message", (event) => {
  const data = event.data;
  if (!data || data.type !== "fp:clear-api-cache") return;
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.keys())
      .then((keys) => Promise.all(
        keys
          .filter((k) => new URL(k.url).pathname.startsWith("/api/"))
          .map((k) => cache.delete(k))))
      .then(() => {
        if (event.ports && event.ports[0]) {
          event.ports[0].postMessage({ type: "fp:api-cache-cleared" });
        }
      })
  );
});

function offlineResponse() {
  return new Response(OFFLINE_HTML, {
    status: 503,
    headers: { "Content-Type": "text/html; charset=utf-8" },
  });
}
"""


def _hex(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def _render_icon(size: int, maskable: bool = False) -> bytes:
    """Ícono de marca: fondo #10243A con tres barras ascendentes #10B981.

    ``maskable=True`` produce un cuadrado completo (sin esquinas
    transparentes) con el contenido dentro de la zona segura central 80%,
    como exigen los instaladores PWA maskable.
    """
    from PIL import Image, ImageDraw

    bg = _hex(BRAND_DARK) + (255,)
    green = _hex(BRAND_GREEN) + (255,)

    if maskable:
        img = Image.new("RGBA", (size, size), bg)
    else:
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw0 = ImageDraw.Draw(img)
        draw0.rounded_rectangle([0, 0, size - 1, size - 1],
                                radius=max(2, size // 8), fill=bg)

    d = ImageDraw.Draw(img)
    # Zona segura: maskable exige contenido dentro del círculo interior 80%.
    margin = int(size * 0.20) if maskable else int(size * 0.14)
    usable = size - 2 * margin
    bar_w = max(1, usable // 4)
    gap = max(1, (usable - 3 * bar_w) // 2)
    baseline = size - margin
    for i, ratio in enumerate((0.45, 0.68, 0.92)):
        x0 = margin + i * (bar_w + gap)
        x1 = x0 + bar_w - 1
        h = max(2, int(usable * ratio))
        d.rectangle([x0, baseline - h, x1, baseline], fill=green)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _manifest() -> dict:
    return {
        "name": "Finanza Pro",
        "short_name": "Finanza",
        "description": ("Plataforma SaaS multiempresa de gestión "
                        "financiera y de préstamos"),
        "lang": "es",
        "dir": "ltr",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "theme_color": BRAND_DARK,
        "background_color": BG_LIGHT,
        "categories": ["finance", "business"],
        "icons": [
            {"src": "/icons/icon-192.png", "sizes": "192x192",
             "type": "image/png", "purpose": "any"},
            {"src": "/icons/icon-512.png", "sizes": "512x512",
             "type": "image/png", "purpose": "any"},
            {"src": "/icons/icon-maskable-512.png", "sizes": "512x512",
             "type": "image/png", "purpose": "maskable"},
        ],
    }


_ICON_CACHE: dict[str, bytes] = {}


def _icon_bytes(name: str) -> bytes:
    if name not in _ICON_CACHE:
        if name == "icon-192.png":
            _ICON_CACHE[name] = _render_icon(192)
        elif name == "icon-512.png":
            _ICON_CACHE[name] = _render_icon(512)
        elif name == "icon-maskable-512.png":
            _ICON_CACHE[name] = _render_icon(512, maskable=True)
        else:
            raise KeyError(name)
    return _ICON_CACHE[name]


@router.get("/manifest.webmanifest", response_class=Response)
def get_manifest() -> Response:
    body = json.dumps(_manifest(), ensure_ascii=False)
    return Response(content=body, media_type="application/manifest+json",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/sw.js", response_class=Response)
def get_service_worker() -> Response:
    return Response(content=SW_JS, media_type="application/javascript",
                    headers={"Cache-Control": "no-cache",
                             "Service-Worker-Allowed": "/"})


@router.get("/icons/{name}", response_class=Response)
def get_icon(name: str) -> Response:
    try:
        data = _icon_bytes(name)
    except KeyError:
        raise HTTPException(status_code=404, detail="Ícono no encontrado")
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=604800"})