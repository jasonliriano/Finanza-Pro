import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api } from './api/client'

interface FetchResult<T> {
  data: T | null
  error: string | null
  loading: boolean
  /** Total del servidor cuando el endpoint envía X-Total-Count (P3: "N de M"). */
  total: number | null
  reload: () => void
}

/**
 * GET con ciclo de vida: carga al montar y cuando cambia `path` o se llama
 * reload(). Descarta respuestas obsoletas (abort + guard de epoch).
 * Si `path` es null no petición alguna (rutas condicionales).
 *
 * Al cambiar `path` y al producirse un error se limpia `data`: nunca se
 * muestra junto a un error un listado rancio de la petición anterior.
 */
export function useFetch<T>(path: string | null): FetchResult<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState<boolean>(!!path)
  const [total, setTotal] = useState<number | null>(null)
  const [tick, setTick] = useState(0)
  const epoch = useRef(0)
  const prevPath = useRef<string | null>(null)

  const reload = useCallback(() => setTick((t) => t + 1), [])

  useEffect(() => {
    const myEpoch = ++epoch.current
    // Cambio de endpoint (p. ej. otra pestaña o parámetros): descartar datos
    // rancios de la consulta anterior de forma síncrona al render.
    if (path !== prevPath.current) {
      prevPath.current = path
      setData(null)
      setError(null)
      setTotal(null)
    }
    if (!path) {
      setLoading(false)
      return
    }
    const ac = new AbortController()
    setLoading(true)
    api<T>(path, {
      signal: ac.signal,
      onHeaders: (h) => {
        const raw = h.get('X-Total-Count')
        if (epoch.current === myEpoch && raw !== null) setTotal(Number(raw) || 0)
      },
    })
      .then((d) => {
        if (epoch.current !== myEpoch) return
        setData(d)
        setError(null)
      })
      .catch((e: unknown) => {
        if (epoch.current !== myEpoch || ac.signal.aborted) return
        setData(null)
        setError(e instanceof ApiError ? e.message : String(e))
      })
      .finally(() => {
        if (epoch.current === myEpoch && !ac.signal.aborted) setLoading(false)
      })
    return () => ac.abort()
  }, [path, tick])

  return { data, error, loading, total, reload }
}

/** Estado simple de acción asíncrona (botones de formulario). */
export function useAction(): {
  busy: boolean
  error: string | null
  ok: string | null
  run: (fn: () => Promise<string | void>) => Promise<void>
  reset: () => void
} {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const run = useCallback(async (fn: () => Promise<string | void>) => {
    setBusy(true)
    setError(null)
    setOk(null)
    try {
      const msg = await fn()
      if (typeof msg === 'string') setOk(msg)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }, [])

  const reset = useCallback(() => {
    setError(null)
    setOk(null)
  }, [])

  return { busy, error, ok, run, reset }
}

// --- Tema (dark mode) ---

const THEME_KEY = 'fp_theme'

function initialTheme(): 'light' | 'dark' {
  const saved = localStorage.getItem(THEME_KEY)
  if (saved === 'light' || saved === 'dark') return saved
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

/**
 * Tema claro/oscuro: clase `dark` en <html> (tailwind darkMode:'class'),
 * persistido en localStorage. El toggle vive en el Layout.
 */
export function useTheme(): { theme: 'light' | 'dark'; toggle: () => void } {
  const [theme, setTheme] = useState<'light' | 'dark'>(initialTheme)

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
    localStorage.setItem(THEME_KEY, theme)
  }, [theme])

  const toggle = useCallback(
    () => setTheme((t) => (t === 'dark' ? 'light' : 'dark')),
    [],
  )
  return { theme, toggle }
}