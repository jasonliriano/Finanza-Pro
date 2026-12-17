/**
 * Primitivos de UI compartidos. Estilos con la paleta fija del proyecto.
 * El dinero se muestra vía fmtMoney/fmtRate (strings, nunca floats).
 * Fase 23 (P3): enums traducidos al español, modales accesibles (Escape,
 * focus trap, scroll lock), ConfirmModal estandarizado y dark mode.
 */
import {
  useCallback, useEffect, useId, useRef, useState,
} from 'react'
import type {
  ButtonHTMLAttributes, InputHTMLAttributes, KeyboardEvent as ReactKeyboardEvent,
  ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes,
} from 'react'
import { IconAlert, IconX } from './icons'
import { fmtMoney } from '../format'

// --- Botones ---

type BtnVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'success'

const btnStyles: Record<BtnVariant, string> = {
  primary: 'bg-brand text-white hover:bg-blue-700 focus-visible:ring-brand',
  secondary: 'bg-white text-ink border border-slate-300 hover:bg-paper focus-visible:ring-slate-400 dark:bg-slate-800 dark:text-slate-100 dark:border-slate-600 dark:hover:bg-slate-700',
  ghost: 'bg-transparent text-slate2 hover:text-ink hover:bg-slate-100 dark:hover:bg-slate-700 dark:hover:text-slate-100',
  danger: 'bg-danger text-white hover:bg-red-700 focus-visible:ring-danger',
  success: 'bg-mint text-white hover:bg-emerald-600 focus-visible:ring-mint',
}

export function Button({
  variant = 'primary', busy, className = '', children, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: BtnVariant; busy?: boolean }) {
  return (
    <button
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium
        transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-1
        disabled:cursor-not-allowed disabled:opacity-50 ${btnStyles[variant]} ${className}`}
      disabled={busy || rest.disabled}
      {...rest}
    >
      {busy && <Spinner className="h-4 w-4" />}
      {children}
    </button>
  )
}

// --- Indicadores ---

export function Spinner({ className = 'h-5 w-5' }: { className?: string }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
    </svg>
  )
}

export function ErrorBox({ message }: { message: string | null }) {
  if (!message) return null
  return (
    <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-danger dark:border-red-900 dark:bg-red-950/40">
      <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{message}</span>
    </div>
  )
}

export function OkBox({ message }: { message: string | null }) {
  if (!message) return null
  return (
    <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-mint dark:border-emerald-900 dark:bg-emerald-950/40">
      {message}
    </div>
  )
}

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white/50 px-6 py-10 text-center text-sm text-slate2 dark:border-slate-700 dark:bg-slate-800/40">
      {children}
    </div>
  )
}

// --- Formularios ---

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-ink dark:text-slate-100">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate2">{hint}</span>}
    </label>
  )
}

const inputCls = `w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-ink
  placeholder:text-slate-400 focus:border-brand focus:outline-none focus:ring-1 focus:ring-brand
  disabled:bg-paper disabled:text-slate2
  dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:disabled:bg-slate-900`

export function Input({ className = '', ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={`${inputCls} ${className}`} {...rest} />
}

/** Input que solo admite dígitos (cédula, RNC, montos numéricos). */
export function DigitsInput({ className = '', onChange, ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...rest}
      className={`${inputCls} ${className}`}
      inputMode="numeric"
      onChange={(e) => {
        const max = e.target.maxLength
        let clean = e.target.value.replace(/\D/g, '')
        if (max > 0) clean = clean.slice(0, max)
        e.target.value = clean
        onChange?.(e)
      }}
    />
  )
}

/** Input de teléfono: dígitos, "+", espacios, guiones y paréntesis. */
export function PhoneInput({ className = '', onChange, ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...rest}
      className={`${inputCls} ${className}`}
      inputMode="tel"
      onChange={(e) => {
        e.target.value = e.target.value.replace(/[^0-9+\-()\s]/g, '')
        onChange?.(e)
      }}
    />
  )
}

export function Select({ className = '', children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={`${inputCls} ${className}`} {...rest}>{children}</select>
  )
}

export function Textarea({ className = '', ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={`${inputCls} ${className}`} {...rest} />
}

// --- Contenedores ---

export function Card({
  title, actions, children, className = '',
}: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-800 ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3 dark:border-slate-700">
          <h2 className="text-sm font-semibold text-navy dark:text-slate-100">{title}</h2>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  )
}

export function PageHeader({
  title, subtitle, actions,
}: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-bold text-navy dark:text-slate-100">{title}</h1>
        {subtitle && <p className="mt-0.5 text-sm text-slate2">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

// --- Tablas ---

export function Table({ headers, children }: { headers: ReactNode[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-800">
      <table className="min-w-full divide-y divide-slate-200 text-sm dark:divide-slate-700">
        <thead className="bg-paper dark:bg-slate-900">
          <tr>
            {headers.map((h, i) => (
              <th key={i} className="px-3 py-2.5 text-left text-xs font-semibold uppercase tracking-wide text-slate2">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 dark:divide-slate-700">{children}</tbody>
      </table>
    </div>
  )
}

export function Td({
  children, className = '', num,
}: { children: ReactNode; className?: string; num?: boolean }) {
  return (
    <td className={`px-3 py-2.5 align-middle ${num ? 'text-right font-mono text-[13px]' : ''} ${className}`}>
      {children}
    </td>
  )
}

// --- Badges de estado / enums en español ---

const statusColors: Record<string, string> = {
  pending: 'bg-amber-100 text-amber-800',
  active: 'bg-blue-100 text-blue-800',
  approved: 'bg-emerald-100 text-emerald-800',
  paid_off: 'bg-emerald-100 text-emerald-800',
  PAID: 'bg-emerald-100 text-emerald-800',
  PENDING: 'bg-slate-100 text-slate-600',
  OVERDUE: 'bg-red-100 text-red-700',
  overdue: 'bg-red-100 text-red-700',
  rejected: 'bg-red-100 text-red-700',
  cancelled: 'bg-slate-100 text-slate-600',
  open: 'bg-amber-100 text-amber-800',
  resolved: 'bg-emerald-100 text-emerald-800',
  closed: 'bg-slate-200 text-slate-600',
  suspended: 'bg-red-100 text-red-700',
  released: 'bg-slate-100 text-slate-600',
  executed: 'bg-purple-100 text-purple-800',
  withdrawn: 'bg-slate-100 text-slate-600',
  low: 'bg-slate-100 text-slate-600',
  normal: 'bg-blue-100 text-blue-800',
  high: 'bg-amber-100 text-amber-800',
  critical: 'bg-red-100 text-red-700',
  PARTIAL: 'bg-amber-100 text-amber-800',
}

/** Etiquetas en español para enums crudos del backend (Badge y selects). */
const ENUM_LABELS: Record<string, string> = {
  // Estados de préstamos
  pending: 'Pendiente',
  active: 'Activo',
  approved: 'Aprobada',
  rejected: 'Rechazada',
  paid_off: 'Pagado',
  overdue: 'En mora',
  cancelled: 'Cancelado',
  suspended: 'Suspendida',
  closed: 'Cerrada',
  open: 'Abierto',
  resolved: 'Resuelto',
  withdrawn: 'Retirado',
  revoked: 'Revocado',
  released: 'Liberado',
  executed: 'Ejecutado',
  // Cronograma (mayúsculas)
  PENDING: 'Pendiente',
  PAID: 'Pagado',
  OVERDUE: 'En mora',
  PARTIAL: 'Parcial',
  // Prioridades
  low: 'Baja',
  normal: 'Normal',
  high: 'Alta',
  critical: 'Crítica',
  // Tipos de documento
  cedula: 'Cédula',
  rnc: 'RNC',
  // Métodos de pago
  cash: 'Efectivo',
  transfer: 'Transferencia',
  check: 'Cheque',
  card: 'Tarjeta',
  savings: 'Ahorros',
  // Tipos de colateral
  vehiculo: 'Vehículo',
  inmueble: 'Inmueble',
  nomina: 'Nómina',
  pagare: 'Pagaré',
  aval_personal: 'Aval personal',
  otro: 'Otro',
  // Entidades de notificaciones
  account: 'Cuenta',
  client: 'Cliente',
  collateral: 'Colateral',
  collection_case: 'Caso de cobro',
  company: 'Empresa',
  investment: 'Inversión',
  journal_entry: 'Asiento contable',
  loan: 'Préstamo',
  loan_application: 'Solicitud',
  payment: 'Pago',
  user: 'Usuario',
  // Roles
  superadmin: 'Superadmin',
  company_admin: 'Admin de empresa',
  manager: 'Gerente',
  credit_officer: 'Oficial de crédito',
  cashier: 'Cajero',
  collector: 'Cobrador',
  accountant: 'Contador',
  auditor: 'Auditor',
  // (el rol "client" ya está cubierto por la entidad "client", mismo valor)
  investor: 'Inversionista',
  // Fase 24: configuración financiera de la empresa (panel proveedor)
  french: 'Francés (cuota fija)',
  german: 'Alemán (amortización fija)',
  flat_interest_at_maturity: 'Interés simple al vencimiento',
  bullet: 'Bala (ballon)',
  half_up: 'Medio arriba',
  half_even: 'Medio par (bancario)',
  down: 'Redondear abajo',
  up: 'Redondear arriba',
  // Periodicidades (Fase 24)
  daily: 'Diario',
  weekly: 'Semanal',
  biweekly: 'Quincenal',
  monthly: 'Mensual',
  quarterly: 'Trimestral',
  semiannual: 'Semestral',
  annual: 'Anual',
}

/** Traduce un valor enum crudo al español; si se desconoce, devuelve el original. */
export function enumLabel(value: string): string {
  return ENUM_LABELS[value] ?? value
}

/** Etiquetas de rol para selects y tablas (P3: nunca mostrar el rol crudo). */
export const ROLE_VALUES = [
  'superadmin', 'company_admin', 'manager', 'credit_officer', 'cashier',
  'collector', 'accountant', 'auditor', 'client', 'investor',
] as const

export function Badge({ value }: { value: string }) {
  const cls = statusColors[value] ?? 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-200'
  return (
    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}>
      {enumLabel(value)}
    </span>
  )
}

export function MoneyCell({ value }: { value: string }) {
  return <span className="font-mono text-[13px]">{fmtMoney(value)}</span>
}

// --- Modal accesible ---

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'

/**
 * Modal accesible: role=dialog, aria-modal, cierre con Escape, focus trap
 * (el foco queda dentro mientras está abierto) y scroll lock del body.
 * Al cerrar devuelve el foco al elemento que lo abrió.
 */
export function Modal({
  title, onClose, children, wide,
}: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const titleId = useId()
  const panelRef = useRef<HTMLDivElement>(null)
  const restoreRef = useRef<HTMLElement | null>(null)

  // Scroll lock + devolver foco al abrir; restaurar al cerrar/desmontar.
  useEffect(() => {
    restoreRef.current = document.activeElement as HTMLElement | null
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const panel = panelRef.current
    const first = panel?.querySelector<HTMLElement>(FOCUSABLE)
    ;(first ?? panel)?.focus()
    return () => {
      document.body.style.overflow = prevOverflow
      restoreRef.current?.focus?.()
    }
  }, [])

  // Escape cierra; Tab cicla dentro del panel (focus trap).
  const onKeyDown = useCallback((e: ReactKeyboardEvent) => {
    if (e.key === 'Escape') {
      e.stopPropagation()
      onClose()
      return
    }
    if (e.key !== 'Tab') return
    const panel = panelRef.current
    if (!panel) return
    const items = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE))
      .filter((el) => el.offsetParent !== null || el === document.activeElement)
    if (items.length === 0) {
      e.preventDefault()
      panel.focus()
      return
    }
    const first = items[0]
    const last = items[items.length - 1]
    const active = document.activeElement as HTMLElement | null
    if (e.shiftKey && (active === first || !panel.contains(active))) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && active === last) {
      e.preventDefault()
      first.focus()
    }
  }, [onClose])

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 p-4 sm:p-8"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className={`w-full ${wide ? 'max-w-3xl' : 'max-w-lg'} rounded-xl bg-white shadow-xl outline-none dark:bg-slate-800`}
      >
        <header className="flex items-center justify-between border-b border-slate-100 px-4 py-3 dark:border-slate-700">
          <h3 id={titleId} className="text-sm font-semibold text-navy dark:text-slate-100">{title}</h3>
          <button onClick={onClose} className="rounded p-1 text-slate2 hover:bg-paper hover:text-ink dark:hover:bg-slate-700 dark:hover:text-slate-100" aria-label="Cerrar">
            <IconX className="h-4 w-4" />
          </button>
        </header>
        <div className="p-4">{children}</div>
      </div>
    </div>
  )
}

// --- Confirmación estandarizada (reemplaza window.confirm) ---

export interface ConfirmState {
  open: boolean
  title: string
  message: string
  confirmLabel?: string
  danger?: boolean
  onConfirm: (() => void | Promise<void>) | null
}

/** Hook + diálogo para confirmaciones uniformes en toda la app. */
export function useConfirm() {
  const [state, setState] = useState<ConfirmState>({
    open: false, title: '', message: '', onConfirm: null,
  })
  const [busy, setBusy] = useState(false)

  const ask = useCallback((
    opts: Omit<ConfirmState, 'open'> & { open?: boolean },
  ) => {
    setState({ open: true, ...opts })
  }, [])

  const cancel = useCallback(() => {
    if (!busy) setState((s) => ({ ...s, open: false }))
  }, [busy])

  const confirm = useCallback(async () => {
    setState((s) => {
      if (s.onConfirm) {
        setBusy(true)
        void Promise.resolve(s.onConfirm()).finally(() => setBusy(false))
      }
      return { ...s, open: false }
    })
  }, [])

  const dialog = state.open ? (
    <ConfirmModal
      title={state.title}
      message={state.message}
      confirmLabel={state.confirmLabel ?? 'Confirmar'}
      danger={state.danger}
      busy={busy}
      onConfirm={confirm}
      onCancel={cancel}
    />
  ) : null

  return { ask, dialog }
}

export function ConfirmModal({
  title, message, confirmLabel = 'Confirmar', danger, busy, onConfirm, onCancel,
}: {
  title: string
  message: string
  confirmLabel?: string
  danger?: boolean
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <Modal title={title} onClose={onCancel}>
      <p className="text-sm text-slate2 dark:text-slate-300">{message}</p>
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="secondary" onClick={onCancel} disabled={busy}>Cancelar</Button>
        <Button variant={danger ? 'danger' : 'primary'} busy={busy} onClick={onConfirm}>
          {confirmLabel}
        </Button>
      </div>
    </Modal>
  )
}