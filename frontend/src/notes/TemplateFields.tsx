import { FieldError, Label, Radio, RadioGroup } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { alerted, type NoteValues, type TemplateDefinition, type TemplateField } from '../records/client'
import { Markdown } from '../records/pages/Markdown'
import { DateInput, Field } from '../ui/forms'
import { useLabel } from './label'
import { RichText } from './RichText'

import '../ui/ui.css'

interface Props {
  definition: TemplateDefinition
  values: NoteValues
  onChange: (field: string, value: unknown) => void
  editable: boolean
  /** Ids de los campos que faltan para firmar: se marcan y dicen por qué. */
  invalid?: string[]
}

/** Los campos de una plantilla: para escribir la nota, para leerla y para la vista previa. */
export function TemplateFields({ definition, values, onChange, editable, invalid = [] }: Props) {
  const { t } = useTranslation()
  const label = useLabel()

  const input = (field: TemplateField) => {
    const id = `campo-${field.id}`
    const value = values[field.id]
    const name = label(field.etiqueta) + (field.obligatorio ? ' *' : '')
    const help = field.ayuda ? label(field.ayuda) : undefined
    const error = invalid.includes(field.id) ? t('nota.faltaCampo') : undefined
    if (!editable) return <ReadField key={field.id} field={field} value={value} />
    switch (field.tipo) {
      case 'texto_enriquecido':
        return (
          <div className="campo" key={field.id}>
            <label htmlFor={id}>{name}</label>
            {help && <p className="ayuda">{help}</p>}
            <RichText
              id={id}
              label={name}
              error={error}
              value={typeof value === 'string' ? value : ''}
              onChange={(md) => onChange(field.id, md)}
            />
            {error && (
              <p className="error-campo" id={`${id}-error`}>
                {error}
              </p>
            )}
          </div>
        )
      case 'si_no':
        return (
          <RadioGroup
            key={field.id}
            id={id}
            className="campo opciones"
            isInvalid={Boolean(error)}
            value={value === true ? 'si' : value === false ? 'no' : null}
            onChange={(v) => onChange(field.id, v === 'si')}
          >
            <Label className="etiqueta-campo">{name}</Label>
            <Radio value="si">{t('nota.si')}</Radio>
            <Radio value="no">{t('nota.no')}</Radio>
            <FieldError className="error-campo">{error}</FieldError>
          </RadioGroup>
        )
      case 'seleccion':
        return (
          <div className="campo" key={field.id}>
            <label htmlFor={id}>{name}</label>
            <select
              id={id}
              aria-invalid={Boolean(error)}
              aria-describedby={error ? `${id}-error` : undefined}
              value={typeof value === 'string' ? value : ''}
              onChange={(e) => onChange(field.id, e.target.value || null)}
            >
              <option value="" />
              {field.opciones?.map((o) => (
                <option key={o.valor} value={o.valor}>
                  {label(o.etiqueta)}
                </option>
              ))}
            </select>
            {error && (
              <p className="error-campo" id={`${id}-error`}>
                {error}
              </p>
            )}
          </div>
        )
      case 'escala':
      case 'numero':
        return (
          <Field
            key={field.id}
            id={id}
            error={error}
            label={name}
            description={help ?? (field.tipo === 'escala' ? `${field.min}–${field.max}` : undefined)}
            type="number"
            value={typeof value === 'number' ? String(value) : ''}
            onChange={(v) => onChange(field.id, v === '' ? null : Number(v))}
          />
        )
      case 'fecha':
        return (
          <DateInput key={field.id} id={id} error={error} label={name} value={typeof value === 'string' ? value : ''} onChange={(v) => onChange(field.id, v || null)} />
        )
      default:
        return (
          <Field key={field.id} id={id} error={error} label={name} description={help} value={typeof value === 'string' ? value : ''} onChange={(v) => onChange(field.id, v)} />
        )
    }
  }

  return <>{definition.campos.map(input)}</>
}

function ReadField({ field, value }: { field: TemplateField; value: unknown }) {
  const { t } = useTranslation()
  const label = useLabel()
  const shown =
    value === undefined || value === null || value === ''
      ? '—'
      : field.tipo === 'si_no'
        ? value
          ? t('nota.si')
          : t('nota.no')
        : field.tipo === 'seleccion'
          ? label(field.opciones?.find((o) => o.valor === value)?.etiqueta ?? String(value))
          : null
  // Lo que dispara una alerta (riesgo suicida: Sí) no puede pesar lo mismo que el resto.
  const alert = shown !== '—' && field.alerta !== undefined && alerted(field, value)
  return (
    <div className="campo-leido">
      <h2>{label(field.etiqueta)}</h2>
      {alert ? (
        <p>
          <span className="etiqueta-estado" data-tono="alerta">
            {t('nota.valorConAlerta', { valor: shown ?? String(value) })}
          </span>
        </p>
      ) : (
        shown ?? (field.tipo === 'texto_enriquecido' ? <Markdown source={String(value)} /> : <p>{String(value)}</p>)
      )}
    </div>
  )
}
