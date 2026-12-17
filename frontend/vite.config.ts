import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// El backend sirve /api/* y las rutas PWA (/sw.js, /manifest.webmanifest, /icons/*).
// En desarrollo se proxeamos al mismo origen para evitar CORS y para que el
// service worker tenga alcance raíz.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/sw.js': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/manifest.webmanifest': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/icons': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
})