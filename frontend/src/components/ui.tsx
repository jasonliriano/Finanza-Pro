/**
 * Primitivos de UI compartidos. Estilos con la paleta fija del proyecto.
 * El dinero se muestra vía fmtMoney/fmtRate (strings, nunca floats).
 */
import type {
  ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from 'react'
import { IconAlert, IconX } from './icons'
import { fmtMoney } from '../format'

// --- Botones ---

type BtnVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'success'

const btnStyles: Record<BtnVariant, string> = {
  primary: 'bg-brand text-white hover:bg-blue-700 focus-visible:ring-brand',
  secondary: 'bg-white text-ink border border-slate-300 hover:bg-paper focus-visible:ring-slate-400',
  ghost: 'bg-transparent text-slate2 hover:text-ink hover:bg-slate-100',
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
    <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-danger">
      <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{message}</span>
    </div>
  )
}

export function OkBox({ message }: { message: string | null }) {
  if (!message) return null
  return (
    <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-mint">
      {message}
    </div>
  )
}

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white/50 px-6 py-10 text-center text-sm text-slate2">
      {children}
    </div>
  )
}

// --- Formularios ---

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-ink">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate2">{hint}</span>}
    </label>
  )
}

const inputCls = `w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-ink
  placeholder:text-slate-400 focus:border-brand focus:outline-none focus:ring-1 focus:ring-brand
  disabled:bg-paper disabled:text-slate2`

export function Input({ className = '', ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={`${inputCls} ${className}`} {...rest} />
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
    <section className={`rounded-xl border border-slate-200 bg-white shadow-sm ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-navy">{title}</h2>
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
        <h1 className="text-xl font-bold text-navy">{title}</h1>
        {subtitle && <p className="mt-0.5 text-sm text-slate2">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

// --- Tablas ---

export function Table({ headers, children }: { headers: ReactNode[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-paper">
          <tr>
            {headers.map((h, i) => (
              <th key={i} className="px-3 py-2.5 text-left text-xs font-semibold uppercase tracking-wide text-slate2">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">{children}</tbody>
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

// --- Badges de estado ---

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

export function Badge({ value }: { value: string }) {
  const cls = statusColors[value] ?? 'bg-slate-100 text-slate-600'
  return (
    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}>
      {value}
    </span>
  )
}

export function MoneyCell({ value }: { value: string }) {
  return <span className="font-mono text-[13px]">{fmtMoney(value)}</span>
}

// --- Modal ---

export function Modal({
  title, onClose, children, wide,
}: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 p-4 sm:p-8"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}
    >
      <div className={`w-full ${wide ? 'max-w-3xl' : 'max-w-lg'} rounded-xl bg-white shadow-xl`}>
        <header className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <h3 className="text-sm font-semibold text-navy">{title}</h3>
          <button onClick={onClose} className="rounded p-1 text-slate2 hover:bg-paper hover:text-ink" aria-label="Cerrar">
            <IconX className="h-4 w-4" />
          </button>
        </header>
        <div className="p-4">{children}</div>
      </div>
    </div>
  )
}