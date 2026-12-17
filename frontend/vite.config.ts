import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Fase 24: un solo codebase, dos modos (VITE_PORTAL=client|provider).
// El modo se pasa como variable de entorno en los scripts npm; Vite expone
// las variables VITE_* del process.env en import.meta.env (loadEnv estándar).
// - client   → portal del prestatario en :3001
// - provider → panel de la empresa en :3002 (por defecto :5173 con `dev`)
const portal = process.env.VITE_PORTAL
const port = portal === 'client' ? 3001 : portal === 'provider' ? 3002 : 5173

// El backend sirve /api/* y las rutas PWA (/sw.js, /manifest.webmanifest, /icons/*).
// En desarrollo se proxeamos al mismo origen para evitar CORS y para que el
// service worker tenga alcance raíz.
export default defineConfig({
  plugins: [react()],
  server: {
    port,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/sw.js': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/manifest.webmanifest': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/icons': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
})