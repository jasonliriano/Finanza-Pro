/**
 * Portal cliente — solicitud de préstamo (POST /api/portal/applications):
 * requiere sesión (portal_write). El backend fija email (del usuario autenticado),
 * moneda y condiciones financieras: el cliente solo aporta identidad, monto y
 * número de cuotas. Identidad según tipo de documento: cédula exige
 * nombre+apellido; RNC exige nombre comercial.
 */
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiForm } from '../api/client'
import type { PortalApplicationIn } from '../api/types'
import { useAction } from '../hooks'
import { isValidMoneyInput } from '../format'
import { ErrorBox, Field, Input, Select, Textarea, Button, DigitsInput, PhoneInput } from '../components/ui'
import { IconCheck } from '../components/icons'
import { ALLOWED_IMAGE_TYPES, MAX_IMAGES, MAX_IMAGE_BYTES } from '../components/CollateralImages'

// Fase 25: tipos de garantía disponibles (deben coincidir con schemas.COLLATERAL_TYPES).
const COLLATERAL_TYPES: Array<{ value: string; label: string }> = [
  { value: 'vehiculo', label: 'Vehículo' },
  { value: 'inmueble', label: 'Inmueble' },
  { value: 'nomina', label: 'Nómina' },
  { value: 'pagare', label: 'Pagaré' },
  { value: 'aval_personal', label: 'Aval personal' },
  { value: 'otro', label: 'Otro' },
]

export default function PortalApplyPage() {
  const act = useAction()
  const [done, setDone] = useState(false)
  const [collateralType, setCollateralType] = useState('')
  const [collateralDesc, setCollateralDesc] = useState('')
  const [collateralValue, setCollateralValue] = useState('')
  const [collateralRef, setCollateralRef] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [fileWarn, setFileWarn] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [form, setForm] = useState<PortalApplicationIn>({
    document_type: 'cedula',
    document_number: '',
    first_name: '',
    last_name: '',
    name: '',
    phone: '',
    amount: '',
    installments: 12,
    notes: '',
  })

  const set = <K extends keyof PortalApplicationIn>(k: K, v: PortalApplicationIn[K]) =>
    setForm((f) => ({ ...f, [k]: v }))

  // Guarda client-side de las imágenes de garantía (tipo, cantidad, tamaño).
  const onPickFiles = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? [])
    if (picked.length === 0) return
    const accepted: File[] = []
    let rejected = 0
    for (const f of picked) {
      if (!ALLOWED_IMAGE_TYPES.includes(f.type)) { rejected++; continue }
      if (f.size > MAX_IMAGE_BYTES) { rejected++; continue }
      accepted.push(f)
    }
    const merged = [...files, ...accepted]
    setFiles(merged.slice(0, MAX_IMAGES))
    if (rejected > 0 || merged.length > MAX_IMAGES) {
      setFileWarn(`Solo se admiten imágenes JPEG/PNG/WebP de hasta 10 MB; máx. ${MAX_IMAGES} archivos. ${rejected > 0 ? `${rejected} descartada(s).` : ''}`)
    } else {
      setFileWarn(null)
    }
    if (fileRef.current) fileRef.current.value = ''
  }

  const removeFile = (idx: number) =>
    setFiles((fs) => fs.filter((_, i) => i !== idx))

  if (done) {
    return (
      <div className="mx-auto max-w-lg">
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-center shadow-sm dark:border-slate-700 dark:bg-slate-800">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-emerald-50 text-mint">
            <IconCheck className="h-6 w-6" />
          </div>
          <h2 className="text-lg font-semibold text-navy dark:text-slate-100">Solicitud enviada</h2>
          <p className="mt-1 text-sm text-slate2">
            Recibimos su solicitud; la financiera la revisará y podrá seguir su estado en
            {' '}
            <Link to="/loans" className="text-brand hover:underline">Mis préstamos</Link>.
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-lg">
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-800">
        <div className="border-b border-slate-200 px-5 py-4 dark:border-slate-700">
          <h1 className="text-lg font-semibold text-navy dark:text-slate-100">Solicitar préstamo</h1>
          <p className="text-sm text-slate2">
            Las condiciones (tasa, cuotas y método) las define la financiera; solo indicates
            el monto y el plazo.
          </p>
        </div>
        <form className="space-y-4 p-5" onSubmit={(e) => {
          e.preventDefault()
          act.run(async () => {
            // Validación local del dinero: mismo patrón que el backend (evita 422).
            if (!isValidMoneyInput(form.amount.trim())) {
              throw new Error('Monto solicitado inválido: use un decimal positivo, p. ej. 50000.00')
            }
            if (collateralValue.trim() && !isValidMoneyInput(collateralValue.trim())) {
              throw new Error('Valor de la garantía inválido: use un decimal positivo, p. ej. 250000.00')
            }
            const created = await api<{ id: string }>('/api/portal/applications', {
              method: 'POST',
              body: {
                ...form,
                document_number: form.document_number.trim(),
                amount: form.amount.trim(),
                first_name: form.first_name?.trim() || null,
                last_name: form.last_name?.trim() || null,
                name: form.name?.trim() || null,
                phone: form.phone?.trim() || null,
                // El backend acepta cadena vacía → null explícito.
                notes: form.notes?.trim() || null,
                // Fase 25: garantía elegida al aplicar (opcional).
                collateral_type: collateralType || null,
                collateral_description: collateralDesc.trim() || null,
                collateral_value: collateralValue.trim() || null,
                collateral_reference: collateralRef.trim() || null,
              },
            })
            // Fase 25: dos pasos — tras crear la solicitud, subimos las fotos
            // (multipart, campo "files") al endpoint de imágenes de la garantía.
            if (files.length > 0 && created?.id) {
              const fd = new FormData()
              files.forEach((f) => fd.append('files', f))
              await apiForm<unknown>(`/api/portal/applications/${created.id}/collateral-images`, fd)
            }
            setDone(true)
          })
        }}>
          {act.error && <ErrorBox message={act.error} />}
          <Field label="Tipo de documento">
            <Select value={form.document_type}
              onChange={(e) => set('document_type', e.target.value as 'cedula' | 'rnc')}>
              <option value="cedula">Cédula</option>
              <option value="rnc">RNC (empresa)</option>
            </Select>
          </Field>
          <Field label="Número de documento" hint="Requerido — solo dígitos">
            <DigitsInput required maxLength={40} value={form.document_number}
              onChange={(e) => set('document_number', e.target.value)} />
          </Field>
          {form.document_type === 'cedula' ? (
            <div className="grid grid-cols-2 gap-3">
              <Field label="Nombre" hint="Requerido">
                <Input required value={form.first_name ?? ''}
                  onChange={(e) => set('first_name', e.target.value)} />
              </Field>
              <Field label="Apellido" hint="Requerido">
                <Input required value={form.last_name ?? ''}
                  onChange={(e) => set('last_name', e.target.value)} />
              </Field>
            </div>
          ) : (
            <Field label="Nombre comercial" hint="Requerido">
              <Input required value={form.name ?? ''}
                onChange={(e) => set('name', e.target.value)} />
            </Field>
          )}
          <Field label="Teléfono">
            <PhoneInput value={form.phone ?? ''}
              onChange={(e) => set('phone', e.target.value)} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Monto solicitado" hint="Formato decimal, p. ej. 50000.00">
              <Input required value={form.amount}
                onChange={(e) => set('amount', e.target.value)} />
            </Field>
            <Field label="Número de cuotas" hint="1 a 1200">
              <Input type="number" min={1} max={1200} value={form.installments}
                onChange={(e) => set('installments', Number(e.target.value) || 1)} />
            </Field>
          </div>

          {/* Fase 25: garantía opcional elegida al aplicar. */}
          <div className="space-y-4 rounded-xl border border-slate-200 p-4 dark:border-slate-700">
            <p className="text-sm font-semibold text-navy dark:text-slate-100">Garantía (opcional)</p>
            <Field label="Tipo de garantía" hint="Si aplica">
              <Select value={collateralType} onChange={(e) => setCollateralType(e.target.value)}>
                <option value="">— Ninguna / no especifica —</option>
                {COLLATERAL_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </Select>
            </Field>
            {collateralType && (
              <>
                <Field label="Descripción de la garantía" hint="p. ej. Vehículo año 2020, placa A123456">
                  <Textarea rows={2} value={collateralDesc}
                    onChange={(e) => setCollateralDesc(e.target.value)} />
                </Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Valor estimado" hint="Decimal positivo">
                    <Input value={collateralValue}
                      onChange={(e) => setCollateralValue(e.target.value)} />
                  </Field>
                  <Field label="Referencia" hint="Placa, número de pagaré, etc.">
                    <Input value={collateralRef}
                      onChange={(e) => setCollateralRef(e.target.value)} />
                  </Field>
                </div>
                <Field label="Fotos de la garantía" hint={`JPEG/PNG/WebP, máx. ${MAX_IMAGES} archivos de 10 MB`}>
                  <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp"
                    multiple onChange={onPickFiles}
                    className="block w-full text-sm text-slate2 file:mr-3 file:rounded-md file:border-0 file:bg-brand file:px-3 file:py-1.5 file:text-white" />
                </Field>
                {fileWarn && <p className="text-sm text-danger">{fileWarn}</p>}
                {files.length > 0 && (
                  <ul className="space-y-1 text-sm text-slate2">
                    {files.map((f, i) => (
                      <li key={`${f.name}-${i}`} className="flex items-center justify-between gap-2">
                        <span className="truncate">{f.name} <span className="text-xs">({(f.size / 1024).toFixed(0)} KB)</span></span>
                        <button type="button" onClick={() => removeFile(i)}
                          className="text-danger hover:underline">Quitar</button>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </div>

          <Field label="Notas" hint="Opcional">
            <Textarea rows={3} value={form.notes ?? ''}
              onChange={(e) => set('notes', e.target.value)} />
          </Field>
          <Button type="submit" busy={act.busy} className="w-full">
            {act.busy ? 'Enviando…' : 'Enviar solicitud'}
          </Button>
        </form>
      </div>
    </div>
  )
}