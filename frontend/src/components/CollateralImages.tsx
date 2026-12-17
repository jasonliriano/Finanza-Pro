/**
 * Fase 25 — Visor de imágenes de garantía compartido.
 *
 * Carga cada binario autenticado (``GET /api/files/{id}`` vía ``apiBlob``)
 * como object-URL y muestra una cuadrícula de miniaturas con un visor a
 * pantalla completa (lightbox). Se reutiliza en el portal cliente (solo
 * lectura) y en el panel proveedor (con borrado). Los object-URL se liberan
 * al desmontar / cambiar la lista para no fugar memoria.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { apiBlob } from '../api/client'
import type { FileMetaOut } from '../api/types'
import { ErrorBox, Modal } from './ui'
import { IconTrash, IconX } from './icons'

// Fase 25: límites de subida client-side (deben coincidir con el backend:
// settings.max_upload_bytes = 10 MB, settings.max_collateral_images = 6).
export const MAX_IMAGE_BYTES = 10 * 1024 * 1024
export const ALLOWED_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const MAX_IMAGES = 6

/** Carga los binarios de ``assets`` y devuelve un mapa id → object-URL. */
function useAssetUrls(assets: FileMetaOut[]) {
  const [urls, setUrls] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  // Conservamos los object-URL vivos para revocarlos al cambiar/desmontar.
  const liveRef = useRef<Record<string, string>>({})

  const revokeAll = useCallback(() => {
    Object.values(liveRef.current).forEach((u) => URL.revokeObjectURL(u))
    liveRef.current = {}
  }, [])

  // Dependemos solo del conjunto de ids, no de la identidad del array.
  const idsKey = assets.map((a) => a.id).join(',')
  useEffect(() => {
    let cancelled = false
    const currentIds = idsKey ? idsKey.split(',') : []
    // Liberamos los object-URL de assets que ya no están en la lista (borrado).
    Object.keys(liveRef.current).forEach((id) => {
      if (!currentIds.includes(id)) {
        URL.revokeObjectURL(liveRef.current[id])
        delete liveRef.current[id]
      }
    })
    if (currentIds.length === 0) {
      setUrls({})
      setError(null)
      return () => { cancelled = true }
    }
    setError(null)
    // Carga cada asset que aún no tengamos en cache.
    const missing = currentIds.filter((id) => !liveRef.current[id])
    if (missing.length === 0) {
      setUrls({ ...liveRef.current })
      return () => { cancelled = true }
    }
    Promise.all(
      missing.map((id) =>
        apiBlob(`/api/files/${id}`)
          .then((blob) => ({ id, url: URL.createObjectURL(blob) }))
          .catch(() => null),
      ),
    ).then((results) => {
      if (cancelled) {
        results.forEach((r) => { if (r) URL.revokeObjectURL(r.url) })
        return
      }
      let anyFailed = false
      results.forEach((r) => {
        if (r) liveRef.current[r.id] = r.url
        else anyFailed = true
      })
      setUrls({ ...liveRef.current })
      setError(anyFailed ? 'No se pudo cargar alguna imagen.' : null)
    })
    return () => { cancelled = true }
    // Solo dependemos del conjunto de ids (ver comentario arriba).
  }, [idsKey, revokeAll])

  // Al desmontar se liberan todos los object-URL.
  useEffect(() => revokeAll, [revokeAll])

  return { urls, error }
}

/** Miniatura clicables + lightbox. ``onDelete`` habilita el modo borrado. */
export function CollateralImageGrid({
  assets, onDelete, emptyLabel = 'Sin imágenes',
}: {
  assets: FileMetaOut[]
  onDelete?: (asset: FileMetaOut) => void
  emptyLabel?: string
}) {
  const { urls, error } = useAssetUrls(assets)
  const [lightbox, setLightbox] = useState<FileMetaOut | null>(null)

  if (assets.length === 0) {
    return <p className="p-4 text-sm text-slate2">{emptyLabel}</p>
  }

  return (
    <div className="space-y-2">
      {error && <ErrorBox message={error} />}
      <div className="flex flex-wrap gap-3">
        {assets.map((a) => {
          const url = urls[a.id]
          return (
            <div key={a.id} className="group relative">
              <button
                type="button"
                onClick={() => url && setLightbox(a)}
                className="block h-24 w-24 overflow-hidden rounded-lg border border-slate-200 bg-paper dark:border-slate-700"
                title={a.original_name ?? 'Imagen'}
              >
                {url ? (
                  <img src={url} alt={a.original_name ?? 'Imagen de garantía'}
                    className="h-full w-full object-cover" />
                ) : (
                  <span className="flex h-full w-full items-center justify-center text-xs text-slate2">…</span>
                )}
              </button>
              {onDelete && (
                <button
                  type="button"
                  onClick={() => onDelete(a)}
                  className="absolute -right-1.5 -top-1.5 flex h-6 w-6 items-center justify-center rounded-full bg-danger text-white shadow"
                  title="Eliminar imagen"
                  aria-label="Eliminar imagen"
                >
                  <IconTrash className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          )
        })}
      </div>

      {lightbox && (
        <Modal title={lightbox.original_name ?? 'Imagen de garantía'}
          onClose={() => setLightbox(null)} wide>
          <div className="relative">
            <button
              type="button"
              onClick={() => setLightbox(null)}
              className="absolute right-2 top-2 flex h-8 w-8 items-center justify-center rounded-full bg-white/80 text-navy shadow hover:bg-white dark:bg-slate-700/80 dark:text-slate-100"
              aria-label="Cerrar"
            >
              <IconX className="h-4 w-4" />
            </button>
            {urls[lightbox.id] && (
              <img src={urls[lightbox.id]} alt={lightbox.original_name ?? 'Imagen'}
                className="mx-auto max-h-[75vh] w-auto rounded-lg" />
            )}
          </div>
        </Modal>
      )}
    </div>
  )
}