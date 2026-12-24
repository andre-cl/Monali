import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Checkbox, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { Field, Notice, Skeleton } from '../ui/forms'
import '../ui/ui.css'
import './org.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

export interface AiInfo {
  activo: boolean
  proveedor: 'openai' | 'anthropic' | Cli
  base_url: string
  modelo: string
  llave_guardada: boolean // el servidor nunca devuelve la llave
  local: boolean
  // Transcripción de sesiones (fase 13e): servicio compatible con /v1/audio/transcriptions.
  transcripcion_url: string
  transcripcion_modelo: string
  transcripcion_llave_guardada: boolean
  transcripcion_local: boolean
  // Planes de suscripción: la CLI oficial, con la sesión que inició el admin en el servidor.
  clis: Record<Cli, { instalada: boolean; login: string }>
}

type Cli = 'claude' | 'codex' | 'gemini' | 'copilot'
const CLIS: Cli[] = ['claude', 'codex', 'gemini', 'copilot']
const isCli = (p: string): p is Cli => (CLIS as string[]).includes(p)

/** Proveedor de IA de la organización (solo admin, fase 13a). Llega apagada. */
export function AiSettings() {
  const { t } = useTranslation()
  const info = useQuery({ queryKey: ['ia'], queryFn: () => api<AiInfo>('/api/ia') })
  return (
    <section aria-labelledby="titulo-ia">
      <div className="encabezado">
        <h1 id="titulo-ia">{t('ia.titulo')}</h1>
      </div>
      <p>{t('ia.intro')}</p>
      <Notice>{t('ia.recomendacion')}</Notice>
      {!info.data ? <Skeleton rows={4} /> : <AiForm info={info.data} />}
    </section>
  )
}

function AiForm({ info }: { info: AiInfo }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [form, setForm] = useState({
    activo: info.activo,
    proveedor: info.proveedor,
    base_url: info.base_url,
    modelo: info.modelo,
    llave: '',
    transcripcion_url: info.transcripcion_url,
    transcripcion_modelo: info.transcripcion_modelo,
    transcripcion_llave: '',
  })
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof form, v: string | boolean) => setForm((f) => ({ ...f, [k]: v }))
  const cli = isCli(form.proveedor) ? form.proveedor : null

  const run = async (work: () => Promise<string>) => {
    setBusy(true)
    try {
      avisar(await work())
    } catch (e) {
      avisarError(mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }
  const save = () =>
    void run(async () => {
      await api('/api/ia', { method: 'PUT', body: cli ? { ...form, base_url: '', llave: '' } : form })
      setForm((f) => ({ ...f, llave: '', transcripcion_llave: '' })) // ya están guardadas: no se reenvían
      await client.invalidateQueries({ queryKey: ['ia'] })
      return t('ia.guardado')
    })
  const test = () =>
    void run(async () => {
      const out = await api<{ modelos: string[] }>('/api/ia/prueba', { method: 'POST' })
      return t('ia.pruebaLista', { modelos: out.modelos.join(', ') || '—' })
    })

  return (
    <div className="consultorio">
      <Form className="form" onSubmit={(e) => (e.preventDefault(), save())}>
        <Checkbox className="casilla" isSelected={form.activo} onChange={(v) => set('activo', v)}>
          <span className="caja" aria-hidden="true">
            <svg viewBox="0 0 18 18">
              <polyline points="3 9.5 7.5 14 15 4.5" />
            </svg>
          </span>
          {t('ia.activa')}
        </Checkbox>
        <div className="campo">
          <label htmlFor="ia-proveedor">{t('ia.proveedor')}</label>
          <select id="ia-proveedor" value={form.proveedor} onChange={(e) => set('proveedor', e.target.value)}>
            <optgroup label={t('ia.grupos.api')}>
              <option value="openai">{t('ia.proveedores.openai')}</option>
              <option value="anthropic">{t('ia.proveedores.anthropic')}</option>
            </optgroup>
            <optgroup label={t('ia.grupos.suscripcion')}>
              {CLIS.map((c) => (
                <option key={c} value={c}>
                  {t(`ia.proveedores.${c}`)}
                </option>
              ))}
            </optgroup>
          </select>
        </div>
        {cli ? (
          <div className="campo">
            <p className="ayuda">{t('ia.suscripcion.login')}</p>
            <code>docker compose exec monali {info.clis[cli].login}</code>
            {!info.clis[cli].instalada && <Notice kind="error">{t('ia.suscripcion.noInstalada')}</Notice>}
            <Notice>{t('ia.suscripcion.personal')}</Notice>
          </div>
        ) : (
          <Field label={t('ia.baseUrl')} description={t(`ia.baseUrlAyuda.${form.proveedor}`)} value={form.base_url} onChange={(v) => set('base_url', v)} autoComplete="off" />
        )}
        <Field label={t('ia.modelo')} description={cli ? t('ia.suscripcion.modelo') : undefined} value={form.modelo} onChange={(v) => set('modelo', v)} autoComplete="off" />
        {!cli && (
          <Field
            label={t('ia.llave')}
            type="password"
            autoComplete="off"
            value={form.llave}
            onChange={(v) => set('llave', v)}
            description={info.llave_guardada ? t('ia.llaveGuardada') : t('ia.llaveAyuda')}
          />
        )}
        <fieldset>
          <legend>{t('ia.transcripcion.titulo')}</legend>
          <p className="ayuda">{t('ia.transcripcion.ayuda')}</p>
          <Field label={t('ia.transcripcion.url')} value={form.transcripcion_url} onChange={(v) => set('transcripcion_url', v)} autoComplete="off" />
          <Field label={t('ia.transcripcion.modelo')} value={form.transcripcion_modelo} onChange={(v) => set('transcripcion_modelo', v)} autoComplete="off" />
          <Field
            label={t('ia.transcripcion.llave')}
            type="password"
            autoComplete="off"
            value={form.transcripcion_llave}
            onChange={(v) => set('transcripcion_llave', v)}
            description={info.transcripcion_llave_guardada ? t('ia.llaveGuardada') : t('ia.llaveAyuda')}
          />
        </fieldset>
        <Button type="submit" className="boton-secundario" isDisabled={busy}>
          {t('ia.guardar')}
        </Button>
      </Form>
      {info.activo && !info.local && <Notice kind="error">{t('ia.nube')}</Notice>}
      {info.activo && info.transcripcion_url && !info.transcripcion_local && <Notice kind="error">{t('ia.transcripcion.nube')}</Notice>}
      {info.activo && (
        <Button className="boton-secundario" onPress={test} isDisabled={busy}>
          {t('ia.probar')}
        </Button>
      )}
    </div>
  )
}
