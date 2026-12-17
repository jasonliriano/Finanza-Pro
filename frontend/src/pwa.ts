/**
 * Fase 23 (P1) — Infraestructura PWA del lado del cliente.
 *
 * El service worker se sirve desde el backend en /sw.js (fuente única de
 * verdad; ver backend/app/routers/pwa.py). Aquí solo se registra y se
 * coordina la purga de la caché de API entre cuentas.
 */

/**
 * Registra el service worker (solo en builds de producción).
 *
 * En desarrollo NO se registra: el SW cachearía respuestas de la API de
 * dev (estrategia network-first con respaldo offline) y confundiría las
 * pruebas al reiniciar el backend. El script en sí se sirve siempre con
 * Cache-Control: no-cache, así que las actualizaciones se propagan solas.
 */
export function registerServiceWorker(): void {
  if (!import.meta.env.PROD) return
  if (!('serviceWorker' in navigator)) return
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch((err) => {
      console.warn('[pwa] No se pudo registrar el service worker:', err)
    })
  })
}

/**
 * Pide al service worker activo que purgue las respuestas /api/* cacheadas.
 *
 * Se invoca al cerrar sesión y al perder la sesión (clearTokens) y al
 * registrar una empresa nueva: así los datos cacheados de una cuenta no
 * quedan visibles desde otra en el mismo navegador (Fase 23 P1.8). Solo
 * borra entradas /api/*; el precache del shell se conserva.
 */
export function purgeApiCache(): void {
  const controller = navigator.serviceWorker?.controller
  if (controller) controller.postMessage({ type: 'fp:clear-api-cache' })
}