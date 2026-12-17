/// <reference types="vite/client" />

// Fase 24: tipado de las variables de entorno expuestas a la aplicación.
// VITE_PORTAL elige el modo de build: 'client' (portal :3001) | 'provider'
// (panel de la empresa :3002). Se fija en los scripts npm (dev:client /
// dev:provider) y Vite lo expone en import.meta.env.
interface ImportMetaEnv {
  readonly VITE_PORTAL?: string
}