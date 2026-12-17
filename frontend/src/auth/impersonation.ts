/**
 * Fase 28: suplantación de empresa (superadmin → panel de una empresa).
 *
 * Antes de suplantar se guardan los tokens propios del superadmin en
 * localStorage (clave `fp_impersonation_backup`); al salir de la suplantación
 * se restauran. El servidor es la fuente de verdad: `get_current_user`
 * valida la claim `imp` del JWT contra la BD en cada petición, así que el
 * respaldo local solo sirve para restaurar la sesión al salir — si se pierde
 * (p. ej. almacenamiento limpiado), el access token caduca y se vuelve a
 * iniciar sesión.
 *
 * Restricciones de diseño (backend): durante la suplantación el rol efectivo
 * es company_admin, por lo que los endpoints superadmin dan 403; el único
 * excepto es POST /api/superadmin/exit, que se autentica por la claim `imp`.
 */
import { getAccessToken, getRefreshToken, setTokens } from '../api/client'

export interface ImpersonationBackup {
  access_token: string
  refresh_token: string | null
  company_id: string
  company_name: string
}

const BACKUP_KEY = 'fp_impersonation_backup'

export function getImpersonationBackup(): ImpersonationBackup | null {
  try {
    const raw = localStorage.getItem(BACKUP_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as ImpersonationBackup
    if (!parsed || typeof parsed.company_id !== 'string' || !parsed.company_id) {
      return null
    }
    return parsed
  } catch {
    return null
  }
}

export function clearImpersonationBackup(): void {
  try {
    localStorage.removeItem(BACKUP_KEY)
  } catch {
    /* almacenamiento no disponible */
  }
}

/**
 * Guarda los tokens actuales del superadmin y activa los de suplantación.
 * Debe llamarse justo después de que POST /api/superadmin/impersonate
 * devuelva el TokenPair con alcance (aún con los tokens propios en
 * localStorage). Tras esto conviene recargar la app para que AuthContext
 * re-resuelva /api/auth/me con la vista transitoria.
 */
export function beginImpersonation(company: { id: string; name: string },
                                   pair: { access_token: string; refresh_token: string }): void {
  const backup: ImpersonationBackup = {
    access_token: getAccessToken() ?? '',
    refresh_token: getRefreshToken(),
    company_id: company.id,
    company_name: company.name,
  }
  try {
    localStorage.setItem(BACKUP_KEY, JSON.stringify(backup))
  } catch {
    /* almacenamiento no disponible: la suplantación funciona igual, pero
       "Salir de suplantación" no podrá restaurar la sesión original */
  }
  setTokens(pair.access_token, pair.refresh_token)
}

/** Restaura los tokens del superadmin guardados antes de suplantar. */
export function restoreSuperadminTokens(): void {
  const backup = getImpersonationBackup()
  if (!backup) return
  setTokens(backup.access_token, backup.refresh_token)
}