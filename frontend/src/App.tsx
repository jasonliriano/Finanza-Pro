/**
 * Router de la aplicación — un código React, dos modos (VITE_PORTAL):
 *
 * - Modo client (:3001): portal del prestatario. Rutas mínimas: login con
 *   código de invitación, mis préstamos, detalle, simulador, solicitar y mi
 *   cuenta. Las condiciones financieras las fija el servidor.
 * - Modo provider (:3002): panel completo de la empresa (dashboard, clientes,
 *   préstamos, contabilidad, etc.) + configuración financiera y códigos de
 *   invitación (solo company_admin).
 *
 * Rutas públicas: /login (ambos modos) y /apply/:token (solo provider:
 * formulario público por enlace de solicitud). El guard redirige a /login si
 * no hay usuario y a / si la ruta excede el rol.
 */
import type { ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth/AuthContext'
import { isClientMode } from './mode'
import { Layout } from './components/Layout'
import { Spinner } from './components/ui'
import LoginPage from './pages/Login'
import PortalLoginPage from './pages/PortalLogin'
import PortalLoansPage from './pages/PortalLoans'
import PortalLoanDetailPage from './pages/PortalLoanDetail'
import PortalSimulatePage from './pages/PortalSimulate'
import PortalApplyPage from './pages/PortalApply'
import DashboardPage from './pages/Dashboard'
import ClientsPage from './pages/Clients'
import LoansPage from './pages/Loans'
import LoanDetailPage from './pages/LoanDetail'
import Applications, { PublicApply } from './pages/Applications'
import CollectionsPage from './pages/Collections'
import AccountingPage from './pages/Accounting'
import InvestmentsPage from './pages/Investments'
import ReportsPage from './pages/Reports'
import NotificationsPage from './pages/Notifications'
import AuditPage from './pages/Audit'
import UsersPage from './pages/Users'
import PlatformPage from './pages/Platform'
import SettingsPage from './pages/Settings'
import FinancialSettingsPage from './pages/FinancialSettings'
import CompanyProfilePage from './pages/CompanyProfile'
import InviteCodesPage from './pages/InviteCodes'

function FullScreenSpinner() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-paper dark:bg-ink">
      <Spinner className="h-8 w-8 text-brand" />
    </div>
  )
}

/** Guard de sesión: exige usuario autenticado; opcionalmente solo superadmin. */
function RequireAuth({ children, superadminOnly = false }: {
  children: ReactNode
  superadminOnly?: boolean
}) {
  const { user, loading, isSuperadmin } = useAuth()
  if (loading) return <FullScreenSpinner />
  if (!user) return <Navigate to="/login" replace />
  if (superadminOnly && !isSuperadmin) return <Navigate to="/" replace />
  return <Layout>{children}</Layout>
}

/** Guard de rol: solo el administrador de la empresa (Fase 24). */
function RequireCompanyAdmin({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  if (loading) return <FullScreenSpinner />
  if (!user) return <Navigate to="/login" replace />
  if (user.role !== 'company_admin') return <Navigate to="/" replace />
  return <Layout>{children}</Layout>
}

/** Rutas del portal cliente (puerto 3001). */
function ClientRoutes() {
  const { user, loading } = useAuth()
  return (
    <Routes>
      <Route path="/login" element={
        loading ? <FullScreenSpinner />
          : user ? <Navigate to="/" replace />
            : <PortalLoginPage />
      } />
      <Route path="/" element={<RequireAuth><PortalLoansPage /></RequireAuth>} />
      <Route path="/loans" element={<RequireAuth><PortalLoansPage /></RequireAuth>} />
      <Route path="/loans/:id" element={<RequireAuth><PortalLoanDetailPage /></RequireAuth>} />
      <Route path="/simulate" element={<RequireAuth><PortalSimulatePage /></RequireAuth>} />
      <Route path="/apply" element={<RequireAuth><PortalApplyPage /></RequireAuth>} />
      <Route path="/notifications" element={<RequireAuth><NotificationsPage /></RequireAuth>} />
      <Route path="/settings" element={<RequireAuth><SettingsPage /></RequireAuth>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

/** Rutas del panel proveedor (puerto 3002). */
function ProviderRoutes() {
  return (
    <Routes>
      {/* Rutas públicas */}
      <Route path="/login" element={<PublicLoginGate />} />
      <Route path="/apply/:token" element={<PublicApply />} />

      {/* Rutas autenticadas */}
      <Route path="/" element={<RequireAuth><DashboardPage /></RequireAuth>} />
      <Route path="/clients" element={<RequireAuth><ClientsPage /></RequireAuth>} />
      <Route path="/loans" element={<RequireAuth><LoansPage /></RequireAuth>} />
      <Route path="/loans/:id" element={<RequireAuth><LoanDetailPage /></RequireAuth>} />
      <Route path="/applications" element={<RequireAuth><Applications /></RequireAuth>} />
      <Route path="/collections" element={<RequireAuth><CollectionsPage /></RequireAuth>} />
      <Route path="/accounting" element={<RequireAuth><AccountingPage /></RequireAuth>} />
      <Route path="/investments" element={<RequireAuth><InvestmentsPage /></RequireAuth>} />
      <Route path="/reports" element={<RequireAuth><ReportsPage /></RequireAuth>} />
      <Route path="/notifications" element={<RequireAuth><NotificationsPage /></RequireAuth>} />
      <Route path="/audit" element={<RequireAuth><AuditPage /></RequireAuth>} />
      <Route path="/users" element={<RequireAuth><UsersPage /></RequireAuth>} />
      <Route path="/platform" element={
        <RequireAuth superadminOnly><PlatformPage /></RequireAuth>
      } />
      <Route path="/settings" element={<RequireAuth><SettingsPage /></RequireAuth>} />
      {/* Fase 24: configuración financiera y códigos de invitación */}
      <Route path="/settings/financial" element={
        <RequireCompanyAdmin><FinancialSettingsPage /></RequireCompanyAdmin>
      } />
      {/* Fase 25: perfil de empresa (contacto + logo para PDFs) */}
      <Route path="/settings/company" element={
        <RequireCompanyAdmin><CompanyProfilePage /></RequireCompanyAdmin>
      } />
      <Route path="/invite-codes" element={
        <RequireCompanyAdmin><InviteCodesPage /></RequireCompanyAdmin>
      } />

      {/* Cualquier otra ruta vuelve al panel */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

/** /login del proveedor: si ya hay sesión se vuelve al panel. */
function PublicLoginGate() {
  const { user, loading } = useAuth()
  if (loading) return <FullScreenSpinner />
  if (user) return <Navigate to="/" replace />
  return <LoginPage />
}

export default function App() {
  return isClientMode ? <ClientRoutes /> : <ProviderRoutes />
}