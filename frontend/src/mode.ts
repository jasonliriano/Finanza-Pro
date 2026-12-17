/**
 * Fase 24 — modo de build "doble puerto" de un único codebase React.
 *
 * `VITE_PORTAL=client`   → portal del prestatario (puerto :3001).
 * `VITE_PORTAL=provider` → panel de la empresa (puerto :3002; es el modo
 *                           por defecto, también con `npm run dev`).
 *
 * El modo se decide en build/dev time (no hay conmutación en runtime): la
 * superficie, el menú y las rutas se filtran estáticamente con esta constante.
 */
export type PortalMode = 'client' | 'provider'

export const PORTAL_MODE: PortalMode =
  import.meta.env.VITE_PORTAL === 'client' ? 'client' : 'provider'

export const isClientMode = PORTAL_MODE === 'client'