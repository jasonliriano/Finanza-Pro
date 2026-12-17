/**
 * Router de la aplicación.
 *
 * - /login y /apply/:token son públicas (no requieren sesión).
 * - El resto de rutas vive dentro del Layout autenticado; el guard redirige a
 *   /login si no hay usuario y a / si la ruta es solo para superadmin.
 */
import type { ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth/AuthContext'
import { Layout } from './components/Layout'
import { Spinner } from './components/ui'
import LoginPage from './pages/Login'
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

export default function App() {
  const { user, loading } = useAuth()

  return (
    <Routes>
      {/* Rutas públicas */}
      <Route path="/login" element={
        loading ? <FullScreenSpinner />
          : user ? <Navigate to="/" replace />
            : <LoginPage />
      } />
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

      {/* Cualquier otra ruta vuelve al panel */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}