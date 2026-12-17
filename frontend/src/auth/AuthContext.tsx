import {
  createContext, useCallback, useContext, useEffect, useMemo, useState,
} from 'react'
import type { ReactNode } from 'react'
import {
  ApiError, api, clearTokens, getAccessToken, getRefreshToken, onSessionLost,
  setTokens,
} from '../api/client'
import { purgeApiCache } from '../pwa'
import type { LoginResponse, PortalRegisterIn, TokenPair, UserOut } from '../api/types'
import { permissionsForRole, type Permission } from './rbac'
import { clearImpersonationBackup } from './impersonation'

interface AuthState {
  user: UserOut | null
  loading: boolean
  login: (email: string, password: string) => Promise<'ok' | 'needs_2fa'>
  login2fa: (email: string, password: string, code: string) => Promise<void>
  registerCompany: (payload: Record<string, unknown>) => Promise<void>
  /** Fase 24: auto-registro de cliente del portal con código de invitación. */
  portalRegister: (payload: PortalRegisterIn) => Promise<void>
  logout: () => Promise<void>
  refreshUser: () => Promise<void>
  can: (perm: Permission) => boolean
  isSuperadmin: boolean
}

const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserOut | null>(null)
  const [loading, setLoading] = useState(true)

  const refreshUser = useCallback(async () => {
    if (!getAccessToken()) {
      setUser(null)
      setLoading(false)
      return
    }
    try {
      const me = await api<UserOut>('/api/auth/me')
      setUser(me)
    } catch {
      setUser(null)
    } finally {
      setLoading(false)
    }
  }, [])

  // Restaurar sesión al montar (el cliente HTTP refresca el access token
  // automáticamente ante 401 si hay refresh token válido).
  useEffect(() => {
    void refreshUser()
    // Fase 28: si la sesión muere (refresh inválido), descarta cualquier
    // respaldo de suplantación obsoleto para no mostrar el banner indebido.
    return onSessionLost(() => {
      clearImpersonationBackup()
      setUser(null)
    })
  }, [refreshUser])

  const login = useCallback(async (email: string, password: string): Promise<'ok' | 'needs_2fa'> => {
    const res = await api<LoginResponse>('/api/auth/login', { method: 'POST', body: { email, password } })
    if (res.requires_2fa) return 'needs_2fa'
    clearImpersonationBackup()
    setTokens(res.access_token, res.refresh_token)
    await refreshUser()
    return 'ok'
  }, [refreshUser])

  const login2fa = useCallback(async (email: string, password: string, code: string) => {
    const res = await api<LoginResponse>('/api/auth/2fa/login', { method: 'POST', body: { email, password, totp_code: code } })
    clearImpersonationBackup()
    setTokens(res.access_token, res.refresh_token)
    await refreshUser()
  }, [refreshUser])

  const registerCompany = useCallback(async (payload: Record<string, unknown>) => {
    const pair = await api<TokenPair>('/api/auth/register-company', { method: 'POST', body: payload })
    // Fase 23 (P1.8): sesión nueva en el mismo navegador → purgar la caché
    // de API del service worker (no mezclar datos de empresas anteriores).
    purgeApiCache()
    clearImpersonationBackup()
    setTokens(pair.access_token, pair.refresh_token)
    await refreshUser()
  }, [refreshUser])

  // Fase 24: registro de cliente del portal (código de invitación → TokenPair).
  // Mismo patrón que registerCompany: purga de caché + tokens + refreshUser.
  const portalRegister = useCallback(async (payload: PortalRegisterIn) => {
    const pair = await api<PortalRegisterIn extends never ? never : TokenPair>('/api/portal/register', { method: 'POST', body: payload })
    purgeApiCache()
    clearImpersonationBackup()
    setTokens(pair.access_token, pair.refresh_token)
    await refreshUser()
  }, [refreshUser])

  const logout = useCallback(async () => {
    try {
      const rt = getRefreshToken()
      if (rt) await api('/api/auth/logout', { method: 'POST', body: { refresh_token: rt } })
    } catch {
      /* logout remoto best-effort */
    }
    clearImpersonationBackup()
    clearTokens()
    setUser(null)
  }, [])

  const can = useCallback((perm: Permission): boolean => {
    if (!user) return false
    if (user.role === 'superadmin') return true // el backend le da '*'
    return permissionsForRole(user.role).includes(perm)
  }, [user])

  const value = useMemo<AuthState>(() => ({
    user,
    loading,
    login,
    login2fa,
    registerCompany,
    portalRegister,
    logout,
    refreshUser,
    can,
    isSuperadmin: user?.role === 'superadmin',
  }), [user, loading, login, login2fa, registerCompany, portalRegister, logout, refreshUser, can])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error('useAuth fuera de AuthProvider')
  return ctx
}

export { ApiError }