import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { DateInput, Field } from '../ui/forms'
import type { Patient } from './types'
import { avisarError, mensajeError } from '../ui/avisos'

export type PatientDraft = Omit<Patient, 'id' | 'alta' | 'ultima_atencion' | 'archivado'>

const EMPTY: PatientDraft = { nombres: '', apellidos: '', fecha_nacimiento: '', sexo: '', telefono: '', email: '', domicilio: '', liga: '', pais: {} }

// shortcut: los campos del país (CURP) están fijos para México; con un segundo país, pedirlos al backend.
const COUNTRY_FIELDS = ['curp'] as const

/** Alta y edición: solo identificación y contacto (capa A). Nada clínico aquí. */
export function PatientForm({
  initial,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  initial?: Patient
  submitLabel: string
  onSubmit: (draft: PatientDraft) => Promise<void>
  onCancel?: () => void
}) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState<PatientDraft>({ ...EMPTY, ...initial, pais: { ...initial?.pais } })
  const [busy, setBusy] = useState(false)
  const [hasLink, setHasLink] = useState(Boolean(initial?.liga))
  const set = (field: keyof PatientDraft) => (value: string) => setDraft({ ...draft, [field]: value })

  const submit = async () => {
    setBusy(true)
    try {
      await onSubmit({ ...draft, fecha_nacimiento: draft.fecha_nacimiento || null, liga: hasLink ? draft.liga : '' })
    } catch (e) {
      avisarError(mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void submit())}>
      <div className="rejilla-campos">
        <Field label={t('pacientes.campos.nombres')} value={draft.nombres} onChange={set('nombres')} isRequired autoComplete="off" />
        <Field label={t('pacientes.campos.apellidos')} value={draft.apellidos} onChange={set('apellidos')} isRequired autoComplete="off" />
        <DateInput label={t('pacientes.campos.fecha_nacimiento')} value={draft.fecha_nacimiento ?? ''} onChange={set('fecha_nacimiento')} />
        <div className="campo">
          <label htmlFor="sexo">{t('pacientes.campos.sexo')}</label>
          <select id="sexo" value={draft.sexo ?? ''} onChange={(e) => set('sexo')(e.target.value)}>
            {['', 'F', 'M', 'X'].map((s) => (
              <option key={s} value={s}>
                {t(`pacientes.sexos.${s}`)}
              </option>
            ))}
          </select>
        </div>
        <Field label={t('pacientes.campos.telefono')} type="tel" value={draft.telefono ?? ''} onChange={set('telefono')} autoComplete="off" />
        <Field label={t('pacientes.campos.email')} type="email" value={draft.email ?? ''} onChange={set('email')} autoComplete="off" />
        <Field label={t('pacientes.campos.domicilio')} value={draft.domicilio ?? ''} onChange={set('domicilio')} autoComplete="off" />
        {COUNTRY_FIELDS.map((f) => (
          <Field
            key={f}
            label={t(`pacientes.campos.${f}`)}
            value={draft.pais?.[f] ?? ''}
            onChange={(v) => setDraft({ ...draft, pais: { ...draft.pais, [f]: v } })}
            autoComplete="off"
          />
        ))}
      </div>
      <div className="casilla-simple">
        <input id="tiene-liga" type="checkbox" checked={hasLink} onChange={(e) => setHasLink(e.target.checked)} />
        <label htmlFor="tiene-liga">{t('pacientes.tieneLiga')}</label>
      </div>
      {hasLink && (
        <div className="rejilla-campos">
          <Field label={t('pacientes.campos.liga')} type="url" value={draft.liga ?? ''} onChange={set('liga')} isRequired autoComplete="off" />
        </div>
      )}
      <div className="acciones">
        <Button type="submit" className="boton" isDisabled={busy}>
          {submitLabel}
        </Button>
        {onCancel && (
          <Button className="boton-secundario" onPress={onCancel}>
            {t('pacientes.cancelar')}
          </Button>
        )}
      </div>
    </Form>
  )
}
