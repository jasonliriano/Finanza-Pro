/**
 * Tour de bienvenida (Fase 23, P3): spotlight sobre las zonas clave de la
 * app. El progreso se persiste en localStorage (clave fp_tour_done) desde el
 * Layout; el botón de ayuda del Layout permite relanzarlo cuando el usuario
 * quiera. Los pasos sin objetivo visible caen a tarjeta centrada.
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { IconX } from './icons'

export const TOUR_KEY = 'fp_tour_done'

interface TourStep {
  /** Selector CSS del elemento a resaltar; null = tarjeta centrada. */
  target: string | null
  title: string
  body: string
}

const STEPS: TourStep[] = [
  {
    target: null,
    title: '¡Bienvenido a Finanza Pro!',
    body: 'La aplicación gestiona el ciclo completo del préstamo: clientes, solicitudes, desembolsos, pagos, mora, cobranza y contabilidad. Este recorrido rápido señala las zonas principales; puedes omitirlo cuando quieras.',
  },
  {
    target: '[data-tour="nav"]',
    title: 'Navegación por rol',
    body: 'El menú muestra únicamente las secciones que tu rol permite ver. En móvil, el menú se abre con el botón de rayas de la cabecera. Cada acción se valida además en el servidor.',
  },
  {
    target: '[data-tour="theme"]',
    title: 'Tema claro u oscuro',
    body: 'Cambia aquí entre modo claro y oscuro. La preferencia se guarda en este dispositivo y se respeta en cada visita.',
  },
  {
    target: '[data-tour="notifications"]',
    title: 'Notificaciones',
    body: 'Cada evento del negocio (préstamo aprobado, pago registrado, caso de cobranza…) genera una notificación enlazada directamente al registro afectado.',
  },
  {
    target: null,
    title: 'Consejos finales',
    body: 'El dinero siempre se muestra con precisión decimal exacta; las listas paginadas indican cuántos elementos hay en total ("N de M"); y las acciones importantes piden confirmación antes de ejecutarse. ¡Disfruta Finanza Pro!',
  },
]

/** Devuelve el rect del primer elemento visible que coincide con el selector. */
function useTargetRect(selector: string | null): DOMRect | null {
  const [rect, setRect] = useState<DOMRect | null>(null)

  useEffect(() => {
    if (!selector) { setRect(null); return }
    const update = () => {
      const els = Array.from(document.querySelectorAll(selector))
      const el = els.find((e) => {
        const r = e.getBoundingClientRect()
        return r.width > 0 && r.height > 0
      })
      setRect(el ? el.getBoundingClientRect() : null)
    }
    update()
    window.addEventListener('resize', update)
    window.addEventListener('scroll', update, true)
    return () => {
      window.removeEventListener('resize', update)
      window.removeEventListener('scroll', update, true)
    }
  }, [selector])

  return rect
}

export function OnboardingTour({ onClose }: { onClose: () => void }) {
  const [idx, setIdx] = useState(0)
  const step = STEPS[idx]
  const rect = useTargetRect(step.target)
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null)
  const cardRef = useRef<HTMLDivElement>(null)
  const nextRef = useRef<HTMLButtonElement>(null)

  const last = idx === STEPS.length - 1

  // Escape cierra; flechas navegan. Enter lo gestiona el botón enfocado.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.stopPropagation(); onClose() }
      else if (e.key === 'ArrowRight') setIdx((i) => Math.min(i + 1, STEPS.length - 1))
      else if (e.key === 'ArrowLeft') setIdx((i) => Math.max(i - 1, 0))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  // Enfoca el botón principal en cada paso (accesibilidad + teclado).
  useEffect(() => { nextRef.current?.focus() }, [idx])

  // Coloca la tarjeta junto al objetivo (abajo; arriba si no cabe) y la
  // mantiene dentro del viewport. Sin objetivo: centrada.
  useLayoutEffect(() => {
    const card = cardRef.current
    if (!card) return
    const vw = window.innerWidth
    const vh = window.innerHeight
    const cw = card.offsetWidth
    const ch = card.offsetHeight
    if (!rect) {
      setPos({ top: Math.max(12, (vh - ch) / 2), left: Math.max(12, (vw - cw) / 2) })
      return
    }
    const pad = 8
    const top0 = rect.top - pad
    const bottom0 = rect.bottom + pad
    let top = bottom0 + 12
    if (top + ch > vh - 12) top = Math.max(12, top0 - ch - 12)
    const left = Math.min(Math.max(12, rect.left - pad), Math.max(12, vw - cw - 12))
    setPos({ top, left })
  }, [rect, idx])

  return (
    <div className="fixed inset-0 z-[70]" role="dialog" aria-modal="true" aria-label={step.title}>
      {/* Oscurece el fondo; con objetivo, el box-shadow recorta el spotlight */}
      {rect ? (
        <div
          className="pointer-events-none fixed rounded-lg ring-2 ring-brand transition-all duration-200"
          style={{
            top: rect.top - 8, left: rect.left - 8,
            width: rect.width + 16, height: rect.height + 16,
            boxShadow: '0 0 0 9999px rgba(2, 6, 23, 0.55)',
          }}
        />
      ) : (
        <div className="fixed inset-0 bg-ink/60" onClick={onClose} />
      )}

      <div
        ref={cardRef}
        className="fixed w-80 rounded-xl border border-slate-200 bg-white p-4 shadow-xl dark:border-slate-700 dark:bg-slate-800"
        style={pos ? { top: pos.top, left: pos.left } : { top: -9999, left: -9999 }}
      >
        <div className="flex items-start justify-between gap-2">
          <h3 className="text-sm font-semibold text-navy dark:text-slate-100">{step.title}</h3>
          <button
            onClick={onClose}
            className="rounded p-1 text-slate2 hover:bg-paper hover:text-ink dark:hover:bg-slate-700 dark:hover:text-slate-100"
            aria-label="Cerrar tour"
          >
            <IconX className="h-4 w-4" />
          </button>
        </div>
        <p className="mt-2 text-sm text-slate2 dark:text-slate-300">{step.body}</p>

        <div className="mt-3 flex items-center justify-between">
          <div className="flex gap-1.5" aria-hidden="true">
            {STEPS.map((_, i) => (
              <span
                key={i}
                className={`h-1.5 w-1.5 rounded-full ${i === idx ? 'bg-brand' : 'bg-slate-300 dark:bg-slate-600'}`}
              />
            ))}
          </div>
          <div className="flex gap-2">
            {idx > 0 && (
              <button
                onClick={() => setIdx((i) => i - 1)}
                className="rounded-lg px-2.5 py-1.5 text-sm text-slate2 hover:bg-paper hover:text-ink dark:hover:bg-slate-700 dark:hover:text-slate-100"
              >
                Anterior
              </button>
            )}
            <button
              ref={nextRef}
              onClick={() => (last ? onClose() : setIdx((i) => i + 1))}
              className="rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-1"
            >
              {last ? 'Finalizar' : idx === 0 ? 'Empezar' : 'Siguiente'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}