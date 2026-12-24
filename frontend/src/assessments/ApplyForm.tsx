import { useState } from 'react'
import { Button, Checkbox, CheckboxGroup, FieldError, Form, Label, Radio, RadioGroup } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { useLabel } from '../notes/label'
import type { ResultContent } from '../records/client'
import { AnswerError, score, type AssessmentDefinition, type AssessmentItem, type Answers } from './score'
import { avisarError } from '../ui/avisos'

interface Props {
  definition: AssessmentDefinition
  /** Cifra y guarda; si falla, lanza el mensaje que se muestra. */
  onSubmit: (content: ResultContent) => Promise<void>
  onCancel?: () => void
  /** h2 bajo el h1 de una página (aplicar, remota); h3 en la vista previa del constructor. */
  level?: 2 | 3
}

/** Contestar una prueba: se califica aquí. Lo usan la sesión y la página remota del paciente. */
export function ApplyForm({ definition, onSubmit, onCancel, level = 3 }: Props) {
  const Title = level === 2 ? 'h2' : 'h3'
  const { t } = useTranslation()
  const label = useLabel()
  const [answers, setAnswers] = useState<Answers>({})
  const [missing, setMissing] = useState<string | null>(null)
  // Solo cuentan los de opción: son los que se califican; texto y casillas son opcionales.
  const graded = definition.reactivos.filter((r) => (r.tipo ?? 'opcion') === 'opcion')
  const answered = graded.filter((r) => answers[r.id] !== undefined).length

  const submit = async () => {
    let scored
    try {
      scored = score(definition, answers)
    } catch (e) {
      if (!(e instanceof AnswerError)) throw e
      setMissing(e.item)
      avisarError(t('mensajes.faltanCampos'))
      document.getElementById(`reactivo-${e.item}`)?.querySelector('input')?.focus()
      return
    }
    try {
      await onSubmit({ respuestas: answers, puntajes: scored.escalas, alertas: scored.alertas })
    } catch (e) {
      avisarError(e instanceof Error && e.message ? e.message : t('app.error'))
    }
  }

  return (
    <Form
      className="form aplicar-prueba"
      onSubmit={(e) => {
        e.preventDefault()
        void submit()
      }}
    >
      <Title>{label(definition.nombre)}</Title>
      {definition.licencia?.aviso && (
        <p className="aviso" role="note">
          {label(definition.licencia.aviso)}
        </p>
      )}
      {definition.instrucciones && <p>{label(definition.instrucciones)}</p>}
      {definition.reactivos.map((item, i) => {
        const title = `${i + 1}. ${label(item.texto)}`
        const set = (v: Answers[string]) => setAnswers((a) => ({ ...a, [item.id]: v }))
        if (item.tipo === 'texto')
          return (
            <div className="campo" key={item.id} id={`reactivo-${item.id}`}>
              <label htmlFor={`texto-${item.id}`}>{title}</label>
              <textarea id={`texto-${item.id}`} rows={4} value={(answers[item.id] as string | undefined) ?? ''} onChange={(e) => set(e.target.value)} />
            </div>
          )
        if (item.tipo === 'casillas')
          return (
            <CheckboxGroup
              key={item.id}
              id={`reactivo-${item.id}`}
              className="campo opciones"
              value={((answers[item.id] as number[] | undefined) ?? []).map(String)}
              onChange={(v) => set(v.map(Number))}
            >
              <Label className="etiqueta-campo">{title}</Label>
              {(item.opciones ?? []).map((o) => (
                <Checkbox key={o.valor} className="casilla" value={String(o.valor)}>
                  <span className="caja" aria-hidden="true">
                    <svg viewBox="0 0 18 18">
                      <polyline points="3 9.5 7.5 14 15 4.5" />
                    </svg>
                  </span>
                  {label(o.etiqueta)}
                </Checkbox>
              ))}
            </CheckboxGroup>
          )
        return (
          <Choice
            key={item.id}
            item={item}
            title={title}
            options={item.opciones ?? definition.opciones ?? []}
            value={answers[item.id] as number | undefined}
            invalid={missing === item.id}
            onChange={(v) => {
              set(v)
              if (missing === item.id) setMissing(null)
            }}
          />
        )
      })}

      <div className="acciones">
        <p className="detalle" aria-live="polite">
          {t('pruebas.contestados', { n: answered, total: graded.length })}
        </p>
        <Button type="submit" className="boton">
          {t('pruebas.guardar')}
        </Button>
        {onCancel && (
          <Button className="boton-secundario" onPress={onCancel}>
            {t('pruebas.cancelar')}
          </Button>
        )}
      </div>
    </Form>
  )
}

/** Un reactivo de opción única (el que se califica). */
function Choice({
  item,
  title,
  options,
  value,
  invalid,
  onChange,
}: {
  item: AssessmentItem
  title: string
  options: NonNullable<AssessmentItem['opciones']>
  value: number | undefined
  invalid: boolean
  onChange: (v: number) => void
}) {
  const { t } = useTranslation()
  const label = useLabel()
  return (
    <RadioGroup
      id={`reactivo-${item.id}`}
      className="campo opciones en-fila"
      isInvalid={invalid}
      value={value === undefined ? null : String(value)}
      onChange={(v) => onChange(Number(v))}
    >
      <Label className="etiqueta-campo">{title}</Label>
      {options.map((o) => (
        <Radio key={o.valor} value={String(o.valor)}>
          {label(o.etiqueta)}
        </Radio>
      ))}
      <FieldError className="error-campo">{t('pruebas.faltaReactivo')}</FieldError>
    </RadioGroup>
  )
}
