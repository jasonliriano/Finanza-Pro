/**
 * Panel proveedor — Perfil de empresa (GET/PUT /api/company/profile):
 * teléfono, dirección, email de contacto, sitio web y logo. Solo el rol
 * company_admin entra; el logo se usa para marcar los PDFs generados
 * (certificado de préstamo, recibos, cartas de balance) y el portal.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, apiBlob, apiForm } from '../api/client'
import type { CompanyProfileIn, CompanyProfileOut } from '../api/types'
import { useAction } from '../hooks'
import { Button, Card, ErrorBox, Field, Input, OkBox, PageHeader, PhoneInput } from '../components/ui'

/** Carga el logo autenticado como object-URL para previsualizarlo. */
function useLogoPreview(logoAssetId: string | null) {
  const [url, setUrl] = useState<string | null>(null)
  const urlRef = useRef<string | null>(null)

  const revoke = useCallback(() => {
    if (urlRef.current) {
      URL.revokeObjectURL(urlRef.current)
      urlRef.current = null
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    if (!logoAssetId) {
      revoke()
      setUrl(null)
      return () => { cancelled = true }
    }
    apiBlob(`/api/files/${logoAssetId}`)
      .then((blob) => {
        if (cancelled) return
        revoke()
        const u = URL.createObjectURL(blob)
        urlRef.current = u
        setUrl(u)
      })
      .catch(() => { if (!cancelled) setUrl(null) })
    return () => { cancelled = true }
  }, [logoAssetId, revoke])

  // Al desmontar la página se libera el object-URL.
  useEffect(() => revoke, [revoke])
  return url
}

export default function CompanyProfilePage() {
  const [profile, setProfile] = useState<CompanyProfileOut | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const act = useAction()
  const [form, setForm] = useState<CompanyProfileIn | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const logoUrl = useLogoPreview(profile?.logo_asset_id ?? null)

  useEffect(() => {
    api<CompanyProfileOut>('/api/company/profile')
      .then(setProfile)
      .catch((e: Error) => setLoadError(e.message))
  }, [])

  // Precarga el formulario una sola vez con lo que trajo el servidor.
  useEffect(() => {
    if (profile && !form) {
      setForm({
        phone: profile.phone ?? '',
        address: profile.address ?? '',
        email: profile.email ?? '',
        website: profile.website ?? '',
      })
    }
  }, [profile, form])

  const set = <K extends keyof CompanyProfileIn>(k: K, v: CompanyProfileIn[K]) =>
    setForm((f) => (f ? { ...f, [k]: v } : f))

  const saveProfile = (e: React.FormEvent) => {
    e.preventDefault()
    if (!form) return
    act.run(async () => {
      const out = await api<CompanyProfileOut>('/api/company/profile', {
        method: 'PUT',
        body: {
          phone: form.phone?.trim() || null,
          address: form.address?.trim() || null,
          email: form.email?.trim() || null,
          website: form.website?.trim() || null,
        },
      })
      setProfile(out)
    })
  }

  const uploadLogo = async (file: File) => {
    act.run(async () => {
      const fd = new FormData()
      fd.append('file', file)
      const out = await apiForm<CompanyProfileOut>('/api/company/logo', fd)
      setProfile(out)
      if (fileRef.current) fileRef.current.value = ''
    })
  }

  const removeLogo = () => {
    act.run(async () => {
      const out = await api<CompanyProfileOut>('/api/company/logo', { method: 'DELETE' })
      setProfile(out)
      if (fileRef.current) fileRef.current.value = ''
    })
  }

  return (
    <div>
      <PageHeader
        title="Perfil de empresa"
        subtitle="Datos de contacto y logo. Se usan para marcar los PDFs (certificados, recibos, cartas de balance) y el portal cliente."
      />

      {loadError && <ErrorBox message={loadError} />}
      {act.error && <ErrorBox message={act.error} />}
      {act.ok && <OkBox message={act.ok} />}

      {form ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <h2 className="mb-3 font-semibold">Datos de contacto</h2>
            <form className="space-y-4" onSubmit={saveProfile}>
              <Field label="Teléfono" hint="Digitos, +, espacios, guiones y paréntesis">
                <PhoneInput value={form.phone ?? ''}
                  onChange={(e) => set('phone', e.target.value)} />
              </Field>
              <Field label="Dirección">
                <Input value={form.address ?? ''} maxLength={300}
                  onChange={(e) => set('address', e.target.value)} />
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Email de contacto">
                  <Input type="email" value={form.email ?? ''}
                    onChange={(e) => set('email', e.target.value)} />
                </Field>
                <Field label="Sitio web" hint="p. ej. https://empresa.com">
                  <Input value={form.website ?? ''}
                    onChange={(e) => set('website', e.target.value)} />
                </Field>
              </div>
              <div className="flex justify-end">
                <Button type="submit" busy={act.busy}>Guardar perfil</Button>
              </div>
            </form>
          </Card>

          <Card>
            <h2 className="mb-3 font-semibold">Logo de la empresa</h2>
            <p className="mb-4 text-sm text-slate2">
              PNG, JPEG o WebP, hasta 10 MB. Aparecerá en los PDFs generados
              (certificado de préstamo, recibos, cartas de balance).
            </p>
            <div className="flex items-center gap-4">
              {logoUrl ? (
                <img src={logoUrl} alt="Logo de la empresa"
                  className="h-24 w-24 rounded-lg border border-slate-200 object-contain bg-white" />
              ) : (
                <div className="flex h-24 w-24 items-center justify-center rounded-lg border border-dashed border-slate-300 text-xs text-slate2">
                  Sin logo
                </div>
              )}
              <div className="space-y-2">
                <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp"
                  className="block text-sm"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) uploadLogo(f)
                  }} />
                <div className="flex gap-2">
                  {profile?.logo_asset_id && (
                    <Button type="button" variant="secondary" busy={act.busy}
                      onClick={removeLogo}>
                      Quitar logo
                    </Button>
                  )}
                </div>
              </div>
            </div>
          </Card>
        </div>
      ) : (
        loadError === null && <p className="text-sm text-slate2">Cargando…</p>
      )}
    </div>
  )
}