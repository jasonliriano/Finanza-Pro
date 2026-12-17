/**
 * Layout autenticado: barra lateral (escritorio) + cabecera móvil con menú
 * desplegable. La navegación se filtra por permisos (UX; el backend manda).
 */
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { isClientMode } from '../mode'
import type { Permission } from '../auth/rbac'
import { useTheme } from '../hooks'
import { api } from '../api/client'
import { purgeApiCache } from '../pwa'
import {
  clearImpersonationBackup, getImpersonationBackup, restoreSuperadminTokens,
} from '../auth/impersonation'
import { Button, enumLabel } from './ui'
import { OnboardingTour, TOUR_KEY } from './OnboardingTour'
import {
  IconAlert, IconBarChart, IconBell, IconBanknote, IconBook, IconGear, IconGlobe,
  IconHelp, IconHome, IconInbox, IconLogout, IconMoon, IconPhone, IconPlus,
  IconSearch, IconShield, IconSun, IconTicket, IconTrendingUp, IconUsers,
} from './icons'

interface NavItem {
  to: string
  label: string
  icon: ReactNode
  perm?: Permission
  superadminOnly?: boolean
  /** Solo el rol company_admin (Fase 24: config financiera y códigos). */
  companyAdminOnly?: boolean
  /** Marca para el tour de onboarding (atributo data-tour). */
  tour?: string
}

export function Layout({ children }: { children: ReactNode }) {
  const { user, can, isSuperadmin, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const { theme, toggle } = useTheme()
  const [menuOpen, setMenuOpen] = useState(false)
  // El tour se ofrece en el primer acceso (persistido en localStorage).
  const [tourOpen, setTourOpen] = useState(() => {
    try { return !localStorage.getItem(TOUR_KEY) } catch { return false }
  })
  // Fase 28: respaldo de suplantación. Se lee en cada render; los flujos de
  // entrar/salir sustituyen los tokens en localStorage, así que el banner
  // aparece/desaparece solo al re-renderizar (entrar recarga la app; salir
  // re-resuelve la identidad con refreshUser).
  const impBackup = getImpersonationBackup()
  const [exitBusy, setExitBusy] = useState(false)

  // Cierra el menú móvil al navegar (cambio de ruta), no solo al cambiar de usuario.
  useEffect(() => { setMenuOpen(false) }, [location])

  const items: NavItem[] = isClientMode
    ? [
        // Portal del prestatario (:3001): superficie mínima, sin condiciones
        // financieras visibles — las fija el servidor.
        { to: '/', label: 'Mis préstamos', icon: <IconBanknote /> },
        { to: '/apply', label: 'Solicitar préstamo', icon: <IconPlus /> },
        { to: '/simulate', label: 'Simulador', icon: <IconBarChart /> },
        // Fase 4: buzón personal (notificaciones de sus préstamos/pagos).
        { to: '/notifications', label: 'Notificaciones', icon: <IconBell /> },
        { to: '/settings', label: 'Mi cuenta', icon: <IconUsers /> },
      ]
    : [
        { to: '/', label: 'Panel', icon: <IconHome /> },
        { to: '/clients', label: 'Clientes', icon: <IconPhone />, perm: 'client_read' },
        { to: '/loans', label: 'Préstamos', icon: <IconBanknote />, perm: 'loan_read' },
        { to: '/applications', label: 'Solicitudes', icon: <IconInbox />, perm: 'loan_read' },
        { to: '/collections', label: 'Cobranzas', icon: <IconSearch />, perm: 'collection_manage' },
        { to: '/accounting', label: 'Contabilidad', icon: <IconBook />, perm: 'accounting_read' },
        { to: '/investments', label: 'Inversionistas', icon: <IconTrendingUp />, perm: 'investor_read' },
        { to: '/reports', label: 'Reportes', icon: <IconBarChart />, perm: 'report_read' },
        { to: '/notifications', label: 'Notificaciones', icon: <IconBell />, tour: 'notifications' },
        { to: '/audit', label: 'Auditoría', icon: <IconShield />, perm: 'audit_read' },
        { to: '/users', label: 'Usuarios', icon: <IconUsers />, perm: 'user_manage' },
        { to: '/platform', label: 'Plataforma', icon: <IconGlobe />, superadminOnly: true },
        // Fase 24: solo el administrador de la empresa configura las condiciones.
        { to: '/settings/financial', label: 'Configuración financiera', icon: <IconGear />, companyAdminOnly: true },
        { to: '/settings/company', label: 'Perfil de empresa', icon: <IconPhone />, companyAdminOnly: true },
        { to: '/invite-codes', label: 'Códigos de invitación', icon: <IconTicket />, companyAdminOnly: true },
        { to: '/settings', label: 'Mi cuenta', icon: <IconUsers /> },
      ]

  const visible = items.filter((it) => {
    if (it.superadminOnly) return isSuperadmin
    if (it.companyAdminOnly) return user?.role === 'company_admin'
    if (!it.perm) return true
    return can(it.perm)
  })

  async function doLogout() {
    await logout()
    navigate('/login', { replace: true })
  }

  // Fase 28: salir de la suplantación. El aviso al servidor es best-effort
  // (revoca los refresh tokens de suplantación); si falla —token caducado,
  // empresa suspendida— aún restauramos la sesión original localmente.
  async function exitImpersonation() {
    setExitBusy(true)
    try {
      await api('/api/superadmin/exit', { method: 'POST' })
    } catch {
      /* best effort: la sesión de suplantación se restaura igualmente */
    }
    restoreSuperadminTokens()
    clearImpersonationBackup()
    purgeApiCache()
    window.location.href = '/platform'
  }

  const navClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
      isActive ? 'bg-brand/10 text-brand' : 'text-slate-300 hover:bg-white/5 hover:text-white'
    }`

  const nav = (
    <nav className="flex flex-col gap-1" data-tour="nav">
      {visible.map((it) => (
        <NavLink
          key={it.to}
          to={it.to}
          end={it.to === '/'}
          className={navClass}
          data-tour={it.tour}
        >
          {it.icon}
          <span>{it.label}</span>
        </NavLink>
      ))}
    </nav>
  )

  return (
    <div className="min-h-screen bg-paper dark:bg-ink">
      {/* Barra lateral escritorio */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 flex-col bg-navy lg:flex">
        <div className="flex items-center gap-2 px-4 py-5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-mint text-white">
            <IconBanknote className="h-5 w-5" />
          </span>
          <div>
            <div className="text-sm font-bold text-white">Finanza Pro</div>
            <div className="text-[11px] text-slate-400">
              {isClientMode ? 'Portal de préstamos' : 'Gestión de préstamos'}
            </div>
          </div>
        </div>
        <div className="flex-1 overflow-y-auto px-3">{nav}</div>
        <div className="border-t border-white/10 px-4 py-3">
          <div className="truncate text-sm font-medium text-white">{user?.full_name}</div>
          <div className="truncate text-xs text-slate-400">{user?.email} · {user ? enumLabel(user.role) : ''}</div>
          <div className="mt-2 flex items-center gap-2">
            <button
              onClick={toggle}
              data-tour="theme"
              className="flex flex-1 items-center gap-2 rounded-lg px-3 py-1.5 text-sm text-slate-300 hover:bg-white/5 hover:text-white"
              aria-label={theme === 'dark' ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
            >
              {theme === 'dark' ? <IconSun className="h-4 w-4" /> : <IconMoon className="h-4 w-4" />}
              {theme === 'dark' ? 'Modo claro' : 'Modo oscuro'}
            </button>
            <button
              onClick={() => setTourOpen(true)}
              className="rounded-lg p-2 text-slate-300 hover:bg-white/5 hover:text-white"
              aria-label="Ver tour de ayuda"
              title="Ver tour de ayuda"
            >
              <IconHelp className="h-4 w-4" />
            </button>
            <button
              onClick={doLogout}
              className="flex flex-1 items-center gap-2 rounded-lg px-3 py-1.5 text-sm text-slate-300 hover:bg-white/5 hover:text-white"
            >
              <IconLogout className="h-4 w-4" /> Salir
            </button>
          </div>
        </div>
      </aside>

      {/* Cabecera móvil */}
      <header className="sticky top-0 z-20 flex items-center justify-between bg-navy px-4 py-3 lg:hidden">
        <div className="text-sm font-bold text-white">Finanza Pro</div>
        <div className="flex items-center gap-1">
          <button
            onClick={toggle}
            data-tour="theme"
            className="rounded-lg p-2 text-slate-300 hover:bg-white/5 hover:text-white"
            aria-label={theme === 'dark' ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
          >
            {theme === 'dark' ? <IconSun className="h-5 w-5" /> : <IconMoon className="h-5 w-5" />}
          </button>
          <button
            onClick={() => setMenuOpen((v) => !v)}
            className="rounded-lg p-2 text-slate-300 hover:bg-white/5 hover:text-white"
            aria-label="Menú"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} className="h-5 w-5">
              <path d="M3 6h18M3 12h18M3 18h18" strokeLinecap="round" />
            </svg>
          </button>
        </div>
      </header>
      {menuOpen && (
        <div className="fixed inset-0 z-40 lg:hidden" onClick={() => setMenuOpen(false)}>
          <div className="absolute inset-0 bg-black/40" />
          <div
            className="absolute inset-y-0 left-0 w-64 overflow-y-auto bg-navy p-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 text-sm font-bold text-white">Finanza Pro</div>
            {nav}
            <button
              onClick={doLogout}
              className="mt-4 flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm text-slate-300 hover:bg-white/5"
            >
              <IconLogout className="h-4 w-4" /> Cerrar sesión
            </button>
          </div>
        </div>
      )}

      <main className="px-4 py-6 lg:ml-60 lg:px-8">
        {/* Fase 28: banner de suplantación — visible en todas las páginas
            del panel mientras haya un respaldo activo de impersonación. */}
        {impBackup && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
            <span className="flex items-center gap-2">
              <IconAlert className="h-4 w-4 shrink-0" />
              <span>
                Estás viendo el panel de <strong>{impBackup.company_name}</strong> como
                administrador de esa empresa (suplantación). Los cambios afectan a sus
                datos reales.
              </span>
            </span>
            <Button variant="danger" busy={exitBusy} onClick={exitImpersonation}>
              Salir de suplantación
            </Button>
          </div>
        )}
        <div className="mx-auto max-w-6xl">{children}</div>
      </main>

      {tourOpen && (
        <OnboardingTour
          onClose={() => {
            try { localStorage.setItem(TOUR_KEY, '1') } catch { /* almacenamiento no disponible */ }
            setTourOpen(false)
          }}
        />
      )}
    </div>
  )
}