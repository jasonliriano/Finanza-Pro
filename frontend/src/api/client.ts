/**
 * Cliente HTTP del contrato Finanza Pro.
 *
 * - Dinero/tasas: SIEMPRE string (nunca se parsea a float aquí).
 * - Auth: Bearer access token; ante 401 se intenta UN refresh single-flight
 *   y se reintenta la petición original una sola vez.
 * - Errores: FastAPI devuelve {detail: ...} (string o lista de validación
 *   422). Se normaliza a ApiError con status + mensaje legible.
 */
import { purgeApiCache } from '../pwa'

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, detail: unknown, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

const ACCESS_KEY = 'fp_access'
/** Exportado para que cualquier módulo que necesite la clave la use de forma
 *  centralizada (nunca literales mágicos como 'fp_refresh'). */
export const REFRESH_KEY = 'fp_refresh'

export function getAccessToken(): string | null {
  return localStorage.getItem(ACCESS_KEY)
}
export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY)
}
export function setTokens(access: string, refresh: string | null): void {
  localStorage.setItem(ACCESS_KEY, access)
  if (refresh !== null) localStorage.setItem(REFRESH_KEY, refresh)
}
export function clearTokens(): void {
  localStorage.removeItem(ACCESS_KEY)
  localStorage.removeItem(REFRESH_KEY)
  // Fase 23 (P1.8): al cerrar sesión / perder la sesión, purgar las
  // respuestas /api/* cacheadas por el service worker (sin fuga entre
  // cuentas del mismo navegador). Best-effort: sin SW no hay nada que purgar.
  purgeApiCache()
}

/** Notifica al AuthContext cuando el refresh falla de verdad (sesión muerta). */
type SessionLostListener = () => void
const sessionLostListeners = new Set<SessionLostListener>()
export function onSessionLost(fn: SessionLostListener): () => void {
  sessionLostListeners.add(fn)
  return () => sessionLostListeners.delete(fn)
}
function emitSessionLost(): void {
  clearTokens()
  for (const fn of sessionLostListeners) fn()
}

function extractMessage(status: number, detail: unknown): string {
  // FastAPI 422: detail es lista de {loc, msg, type}
  if (Array.isArray(detail)) {
    const parts = detail.map((d) => {
      const o = d as { loc?: (string | number)[]; msg?: string }
      const field = Array.isArray(o?.loc) ? o.loc.filter((x) => x !== 'body').join('.') : ''
      return field ? `${field}: ${o?.msg ?? 'inválido'}` : String(o?.msg ?? 'inválido')
    })
    return parts.join('; ') || 'Datos inválidos'
  }
  if (typeof detail === 'string' && detail) return detail
  if (status === 401) return 'Sesión expirada. Inicie sesión de nuevo.'
  if (status === 403) return 'No tiene permiso para esta acción.'
  if (status === 404) return 'No encontrado.'
  if (status === 409) return 'Conflicto: la operación entra en conflicto con el estado actual.'
  if (status === 422) return 'Datos inválidos.'
  if (status === 423) return 'Cuenta bloqueada temporalmente. Intente de nuevo en 15 minutos.'
  if (status === 429) return 'Demasiadas solicitudes. Espere un momento.'
  return `Error ${status}`
}

let refreshInFlight: Promise<string | null> | null = null

/** Refresca el access token (single-flight: varias llamadas comparten una petición). */
function refreshToken(): Promise<string | null> {
  const rt = getRefreshToken()
  if (!rt) return Promise.resolve(null)
  if (!refreshInFlight) {
    refreshInFlight = fetch('/api/auth/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: rt }),
    })
      .then(async (res) => {
        if (!res.ok) return null
        const pair = (await res.json()) as { access_token: string; refresh_token: string }
        setTokens(pair.access_token, pair.refresh_token)
        return pair.access_token
      })
      .catch(() => null)
      .finally(() => {
        refreshInFlight = null
      })
  }
  return refreshInFlight
}

interface RequestOptions {
  method?: string
  body?: unknown
  query?: Record<string, string | number | boolean | undefined | null>
  signal?: AbortSignal
  /** Fase 23 (P3): acceso a headers de respuesta (p. ej. X-Total-Count). */
  onHeaders?: (headers: Headers) => void
}

function buildUrl(path: string, query?: RequestOptions['query']): string {
  let url = path.startsWith('/') ? path : `/${path}`
  if (query) {
    const params = new URLSearchParams()
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null && v !== '') params.set(k, String(v))
    }
    const qs = params.toString()
    if (qs) url += (url.includes('?') ? '&' : '?') + qs
  }
  return url
}

async function rawFetch(path: string, opts: RequestOptions): Promise<Response> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  const token = getAccessToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  return fetch(buildUrl(path, opts.query), {
    method: opts.method ?? 'GET',
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    signal: opts.signal,
  })
}

/** Rutas cuyo 401 significa credenciales inválidas (no access token caducado):
 *  ahí NO se reintenta con refresh. El resto de /api/auth/ sí puede refrescar. */
function isCredentialPath(path: string): boolean {
  return path === '/api/auth/login' || path === '/api/auth/2fa/login'
    || path === '/api/auth/register-company'
}

/** Ejecuta una petición; ante 401 intenta refresh + reintento una vez. */
export async function api<T = unknown>(path: string, opts: RequestOptions = {}): Promise<T> {
  let res = await rawFetch(path, opts)
  if (res.status === 401 && getRefreshToken() && !isCredentialPath(path)) {
    const newAccess = await refreshToken()
    if (newAccess) {
      res = await rawFetch(path, opts)
    }
  }
  opts.onHeaders?.(res.headers)
  if (res.status === 401) {
    // Si la petición llevaba access token y sigue 401, la sesión está muerta.
    if (getAccessToken()) emitSessionLost()
    throw new ApiError(401, null, extractMessage(401, null))
  }
  if (res.status === 204) return undefined as T
  let body: unknown = null
  const text = await res.text()
  if (text) {
    try {
      body = JSON.parse(text)
    } catch {
      body = text
    }
  }
  if (!res.ok) {
    const detail = (body as { detail?: unknown })?.detail ?? body
    throw new ApiError(res.status, detail, extractMessage(res.status, detail))
  }
  return body as T
}

async function formFetch(path: string, form: FormData, method: string): Promise<Response> {
  // NO se fija Content-Type: el navegador lo genera con el boundary multipart.
  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = getAccessToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  return fetch(buildUrl(path), { method, headers, body: form })
}

/** Subida multipart (Fase 25: logo de empresa, imágenes de garantías).
 *  Reintenta una vez ante 401 con refresh, igual que ``api``. */
export async function apiForm<T = unknown>(path: string, form: FormData,
                                          method = 'POST'): Promise<T> {
  let res = await formFetch(path, form, method)
  if (res.status === 401 && getRefreshToken() && !isCredentialPath(path)) {
    const newAccess = await refreshToken()
    if (newAccess) res = await formFetch(path, form, method)
  }
  if (res.status === 401) {
    if (getAccessToken()) emitSessionLost()
    throw new ApiError(401, null, extractMessage(401, null))
  }
  let body: unknown = null
  const text = await res.text()
  if (text) {
    try { body = JSON.parse(text) } catch { body = text }
  }
  if (!res.ok) {
    const detail = (body as { detail?: unknown })?.detail ?? body
    throw new ApiError(res.status, detail, extractMessage(res.status, detail))
  }
  return body as T
}

/** Descarga binaria autenticada (p. ej. contrato PDF). */
export async function apiBlob(path: string, query?: RequestOptions['query']): Promise<Blob> {
  const headers: Record<string, string> = {}
  const token = getAccessToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  const res = await fetch(buildUrl(path, query), { headers })
  if (!res.ok) {
    let detail: unknown = null
    try {
      detail = JSON.parse(await res.text())
    } catch {
      /* cuerpo no JSON */
    }
    throw new ApiError(res.status, detail, extractMessage(res.status, detail))
  }
  return res.blob()
}