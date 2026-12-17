import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { AuthProvider } from './auth/AuthContext'
import { isClientMode } from './mode'
import { registerServiceWorker } from './pwa'
import './index.css'

// Fase 23 (P1): registra el service worker (solo en producción).
// Fase 24: el portal del cliente (:3001) no registra service worker — su
// superficie es mínima y evitar cachés de API entre cuentas/puertos.
if (!isClientMode) registerServiceWorker()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <App />
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
)