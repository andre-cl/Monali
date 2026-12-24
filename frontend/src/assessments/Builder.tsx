import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Checkbox } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { api, ApiError } from '../api/client'
import { canEditTemplates } from '../app/nav'
import { useMe } from '../app/session'
import { useLabel } from '../notes/label'
import { Field, Notice, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import '../templates/templates.css'
import { ApplyForm } from './ApplyForm'
import { addItem, forSave, fromDefinition, newKey, newScaleId, setText } from './builder'
import type { AssessmentDefinition, AssessmentItem, AssessmentScale } from './score'
import './assessments.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface AssessmentOut {
  id: number
  clave: string
  incluida: boolean
  archivada: boolean
  version: number
  fuente: string
  definicion: AssessmentDefinition
}

const BLANK: AssessmentDefinition = { clave: '', nombre: '', reactivos: [] }
const SETTINGS = '/?ajustes=pruebas'

/** /pruebas/:id: el constructor de pruebas propias, como un formulario. Genera la misma definición
 * que el YAML de las incluidas, que valida el servidor (fase 8d). */
export function AssessmentBuilder() {
  const { id = 'nueva' } = useParams()
  const [params] = useSearchParams()
  const from = params.get('desde')
  const isNew = id === 'nueva'
  const sourceId = isNew ? from : id
  const loaded = useQuery({
    queryKey: ['prueba-editable', sourceId],
    queryFn: () => api<AssessmentOut>(`/api/pruebas/${sourceId}`),
    enabled: sourceId !== null,
  })
  if (sourceId !== null && loaded.isPending) return <Skeleton />
  // `key`: al guardar una versión nueva el editor arranca de lo guardado.
  return <Editor key={`${id}-${loaded.data?.version ?? 0}`} isNew={isNew} copyOf={from} current={isNew ? null : (loaded.data ?? null)} source={loaded.data} />
}

function Editor({ isNew, copyOf, current, source }: { isNew: boolean; copyOf: string | null; current: AssessmentOut | null; source?: AssessmentOut }) {
  const { t, i18n } = useTranslation()
  const label = useLabel()
  // Cambia solo el idioma de la interfaz en los textos que vienen por idioma (las incluidas duplicadas).
  const text = (old: Parameters<typeof setText>[0], v: string) => setText(old, v, i18n.language)
  const me = useMe()
  const readOnly = useReadOnly()
  const client = useQueryClient()
  const navigate = useNavigate()
  // Al crearla se navega a /pruebas/:id y el editor se vuelve a montar: el aviso llega por el estado.
  const [def, setDef] = useState<AssessmentDefinition>(() =>
    source ? fromDefinition(copyOf ? { ...source.definicion, nombre: text(source.definicion.nombre, t('pruebas.copiaDe', { nombre: label(source.definicion.nombre) })) } : source.definicion) : addItem(BLANK),
  )
  const [errors, setErrors] = useState<string[]>([])
  const editable = canEditTemplates(me.data?.rol) && !readOnly && !current?.incluida

  if (!isNew && !current) return <Notice kind="error">{t('paginas.noEncontrada.texto')}</Notice>

  const setItem = (i: number, change: Partial<AssessmentItem>) =>
    setDef((d) => ({ ...d, reactivos: d.reactivos.map((r, j) => (j === i ? { ...r, ...change } : r)) }))
  const moveItem = (i: number, by: -1 | 1) =>
    setDef((d) => {
      const list = [...d.reactivos]
      ;[list[i], list[i + by]] = [list[i + by], list[i]]
      return { ...d, reactivos: list }
    })
  const removeItem = (i: number) => setDef((d) => ({ ...d, reactivos: d.reactivos.filter((_, j) => j !== i) }))
  const setScale = (i: number, change: Partial<AssessmentScale>) =>
    setDef((d) => ({ ...d, escalas: (d.escalas ?? []).map((s, j) => (j === i ? { ...s, ...change } : s)) }))
  const scored = def.reactivos.filter((r) => (r.tipo ?? 'opcion') === 'opcion')

  const save = async () => {
    setErrors([])
    const body = forSave({ ...def, clave: current?.clave ?? newKey(label(def.nombre)) })
    try {
      const out = await api<AssessmentOut>(isNew ? '/api/pruebas' : `/api/pruebas/${current!.id}/versiones`, { method: 'POST', body: { definicion: body } })
      await client.invalidateQueries({ queryKey: ['pruebas'] })
      await client.invalidateQueries({ queryKey: ['prueba-editable'] })
      avisar(t('pruebas.guardada', { version: out.version }))
      if (isNew) navigate(`/pruebas/${out.id}`, { replace: true })
    } catch (e) {
      const found = e instanceof ApiError ? (e.extra.errores as { mensaje: string }[] | undefined) : undefined
      setErrors(found?.map((x) => x.mensaje) ?? [])
      avisarError(found ? t('mensajes.revisaErrores') : mensajeError(e, t))
    }
  }

  const archive = async (archivada: boolean) => {
    await api(`/api/pruebas/${current!.id}`, { method: 'PATCH', body: { archivada } })
    await client.invalidateQueries({ queryKey: ['pruebas'] })
    await client.invalidateQueries({ queryKey: ['prueba-editable'] })
    avisar(t(archivada ? 'mensajes.archivada' : 'mensajes.restaurada'))
  }

  return (
    <section aria-labelledby="titulo">
      <div className="encabezado">
        <div>
          <p className="migas">
            <Link to={SETTINGS}>{t('pruebas.volver')}</Link>
          </p>
          <h1 id="titulo">{isNew ? t('pruebas.nueva') : label(def.nombre) || t('pruebas.editar')}</h1>
        </div>
        {current && (
          <p className="detalle">
            {t('plantillas.versionN', { version: current.version })}
            {current.archivada && ` · ${t('plantillas.archivada')}`}
          </p>
        )}
      </div>
      {current?.incluida && (
        <Notice>
          {t('pruebas.incluidaTexto')}{' '}
          {canEditTemplates(me.data?.rol) && !readOnly && <Link to={`/pruebas/nueva?desde=${current.id}`}>{t('pruebas.duplicar')}</Link>}
        </Notice>
      )}
      <div className="editor-plantilla">
        {editable ? (
          <form className="form constructor" onSubmit={(e) => e.preventDefault()}>
            <Field label={t('pruebas.nombre')} value={label(def.nombre)} onChange={(v) => setDef((d) => ({ ...d, nombre: text(d.nombre, v) }))} isRequired />
            <div className="campo">
              <label htmlFor="prueba-instrucciones">{t('pruebas.instrucciones')}</label>
              <textarea
                id="prueba-instrucciones"
                rows={3}
                value={label(def.instrucciones)}
                onChange={(e) => setDef((d) => ({ ...d, instrucciones: text(d.instrucciones, e.target.value) }))}
              />
            </div>

            <h2 className="seccion-titulo">{t('pruebas.preguntas')}</h2>
            <ol className="preguntas">
              {def.reactivos.map((item, i) => (
                <li key={item.id} className="pregunta">
                  <ItemEditor
                    item={item}
                    n={i + 1}
                    onChange={(c) => setItem(i, c)}
                    onUp={i > 0 ? () => moveItem(i, -1) : undefined}
                    onDown={i < def.reactivos.length - 1 ? () => moveItem(i, 1) : undefined}
                    onRemove={def.reactivos.length > 1 ? () => removeItem(i) : undefined}
                  />
                </li>
              ))}
            </ol>
            <Button className="boton-secundario" onPress={() => setDef(addItem)}>
              {t('pruebas.agregarPregunta')}
            </Button>

            <h2 className="seccion-titulo">{t('pruebas.escalas')}</h2>
            <p className="detalle">{t('pruebas.escalasTexto')}</p>
            {(def.escalas ?? []).map((scale, i) => (
              <fieldset key={scale.id} className="pregunta">
                <legend>{label(scale.nombre) || t('pruebas.escalaN', { n: i + 1 })}</legend>
                <Field label={t('pruebas.nombreEscala')} value={label(scale.nombre)} onChange={(v) => setScale(i, { nombre: text(scale.nombre, v) })} isRequired />
                <fieldset className="interruptores">
                  <legend>{t('pruebas.preguntasEscala')}</legend>
                  {scored.map((r) => {
                    const ids = scale.reactivos ?? scored.map((x) => x.id)
                    return (
                      <label key={r.id} className="casilla-simple">
                        <input
                          type="checkbox"
                          checked={ids.includes(r.id)}
                          onChange={(e) => {
                            const next = e.target.checked ? [...ids, r.id] : ids.filter((x) => x !== r.id)
                            setScale(i, { reactivos: next.length === scored.length ? undefined : next })
                          }}
                        />
                        {`${def.reactivos.indexOf(r) + 1}. ${label(r.texto)}`}
                      </label>
                    )
                  })}
                </fieldset>
                <h3>{t('pruebas.cortes')}</h3>
                <p className="detalle">{t('pruebas.cortesTexto')}</p>
                {(scale.cortes ?? []).map((cut, j) => {
                  const setCut = (c: Partial<typeof cut>) => setScale(i, { cortes: scale.cortes!.map((x, k) => (k === j ? { ...x, ...c } : x)) })
                  return (
                    <div key={j} className="fila-corte">
                      <Field label={t('pruebas.desde')} type="number" value={String(cut.desde)} onChange={(v) => setCut({ desde: Number(v) })} />
                      <Field label={t('pruebas.hasta')} type="number" value={String(cut.hasta)} onChange={(v) => setCut({ hasta: Number(v) })} />
                      <Field label={t('pruebas.interpretacion')} value={label(cut.etiqueta)} onChange={(v) => setCut({ etiqueta: text(cut.etiqueta, v) })} />
                      <Button className="boton-secundario" onPress={() => setScale(i, { cortes: scale.cortes!.filter((_, k) => k !== j) })}>
                        {t('pruebas.quitar')}
                      </Button>
                    </div>
                  )
                })}
                <div className="acciones">
                  <Button className="boton-secundario" onPress={() => setScale(i, { cortes: [...(scale.cortes ?? []), { desde: 0, hasta: 0, etiqueta: '' }] })}>
                    {t('pruebas.agregarCorte')}
                  </Button>
                  <Button className="boton-secundario" onPress={() => setDef((d) => ({ ...d, escalas: d.escalas!.filter((_, k) => k !== i) }))}>
                    {t('pruebas.quitarEscala')}
                  </Button>
                </div>
              </fieldset>
            ))}
            <Button className="boton-secundario" onPress={() => setDef((d) => ({ ...d, escalas: [...(d.escalas ?? []), { id: newScaleId(d), nombre: '' }] }))}>
              {t('pruebas.agregarEscala')}
            </Button>

            <h2 className="seccion-titulo">{t('pruebas.alertas')}</h2>
            <p className="detalle">{t('pruebas.alertasTexto')}</p>
            {(def.alertas ?? []).map((alert, i) => {
              const setAlert = (c: Partial<typeof alert>) => setDef((d) => ({ ...d, alertas: d.alertas!.map((x, k) => (k === i ? { ...x, ...c } : x)) }))
              return (
                <div key={i} className="fila-corte">
                  <div className="campo">
                    <label htmlFor={`alerta-${i}`}>{t('pruebas.pregunta')}</label>
                    <select id={`alerta-${i}`} value={alert.reactivo} onChange={(e) => setAlert({ reactivo: e.target.value })}>
                      {scored.map((r) => (
                        <option key={r.id} value={r.id}>
                          {`${def.reactivos.indexOf(r) + 1}. ${label(r.texto)}`}
                        </option>
                      ))}
                    </select>
                  </div>
                  <Field label={t('pruebas.alMenos')} type="number" value={String(alert.al_menos)} onChange={(v) => setAlert({ al_menos: Number(v) })} />
                  <Button className="boton-secundario" onPress={() => setDef((d) => ({ ...d, alertas: d.alertas!.filter((_, k) => k !== i) }))}>
                    {t('pruebas.quitar')}
                  </Button>
                </div>
              )
            })}
            {scored.length > 0 && (
              <Button
                className="boton-secundario"
                onPress={() => setDef((d) => ({ ...d, alertas: [...(d.alertas ?? []), { reactivo: scored[0].id, al_menos: 1 }] }))}
              >
                {t('pruebas.agregarAlerta')}
              </Button>
            )}

            {errors.length > 0 && (
              <ul className="errores-plantilla" aria-live="polite">
                {errors.map((e, i) => (
                  <li key={i}>{e}</li>
                ))}
              </ul>
            )}
            <div className="acciones">
              <Button className="boton" onPress={() => void save()}>
                {isNew ? t('pruebas.crear') : t('pruebas.guardarVersion')}
              </Button>
              {current && (
                <Button className="boton-secundario" onPress={() => void archive(!current.archivada)}>
                  {current.archivada ? t('plantillas.reactivar') : t('plantillas.archivar')}
                </Button>
              )}
            </div>
          </form>
        ) : (
          current && (
            <details className="fuente">
              <summary>{t('pruebas.verYaml')}</summary>
              <pre>{current.fuente}</pre>
            </details>
          )
        )}
        <section className="vista-previa" aria-labelledby="previa-titulo">
          <h2 className="seccion-titulo" id="previa-titulo">
            {t('plantillas.vistaPrevia')}
          </h2>
          <p className="detalle">{t('pruebas.vistaPreviaTexto')}</p>
          {/* Solo para ver cómo queda: no guarda nada. */}
          <ApplyForm key={JSON.stringify(def)} definition={def} onSubmit={async () => {}} />
        </section>
      </div>
      {editable && current && (
        <details className="fuente">
          <summary>{t('pruebas.verYaml')}</summary>
          <pre>{current.fuente}</pre>
        </details>
      )}
    </section>
  )
}

function ItemEditor({
  item,
  n,
  onChange,
  onUp,
  onDown,
  onRemove,
}: {
  item: AssessmentItem
  n: number
  onChange: (c: Partial<AssessmentItem>) => void
  onUp?: () => void
  onDown?: () => void
  onRemove?: () => void
}) {
  const { t, i18n } = useTranslation()
  const label = useLabel()
  const text = (old: Parameters<typeof setText>[0], v: string) => setText(old, v, i18n.language)
  const kind = item.tipo ?? 'opcion'
  const options = item.opciones ?? []
  const setOption = (i: number, c: Partial<(typeof options)[number]>) => onChange({ opciones: options.map((o, j) => (j === i ? { ...o, ...c } : o)) })
  return (
    <>
      <div className="fila-corte">
        <Field label={t('pruebas.preguntaN', { n })} value={label(item.texto)} onChange={(v) => onChange({ texto: text(item.texto, v) })} isRequired />
        <div className="campo">
          <label htmlFor={`tipo-${item.id}`}>{t('pruebas.tipo')}</label>
          <select
            id={`tipo-${item.id}`}
            value={kind}
            onChange={(e) => {
              const tipo = e.target.value as NonNullable<AssessmentItem['tipo']>
              // Opción es el tipo por omisión: no se escribe, así el YAML queda como el de las incluidas.
              onChange({ tipo: tipo === 'opcion' ? undefined : tipo, opciones: tipo === 'texto' ? undefined : options.length ? options : [{ valor: 0, etiqueta: '' }, { valor: 1, etiqueta: '' }] })
            }}
          >
            <option value="opcion">{t('pruebas.tipoOpcion')}</option>
            <option value="casillas">{t('pruebas.tipoCasillas')}</option>
            <option value="texto">{t('pruebas.tipoTexto')}</option>
          </select>
        </div>
      </div>
      <p className="detalle">{t('pruebas.idPregunta', { id: item.id })}</p>
      {kind !== 'texto' && (
        <fieldset className="opciones-pregunta">
          <legend>{t('pruebas.opciones')}</legend>
          {options.map((o, i) => (
            <div key={i} className="fila-corte">
              <Field label={t('pruebas.opcionN', { n: i + 1 })} value={label(o.etiqueta)} onChange={(v) => setOption(i, { etiqueta: text(o.etiqueta, v) })} />
              {kind === 'opcion' && <Field label={t('pruebas.valor')} type="number" value={String(o.valor)} onChange={(v) => setOption(i, { valor: Number(v) })} />}
              {options.length > 2 && (
                <Button className="boton-secundario" onPress={() => onChange({ opciones: options.filter((_, j) => j !== i) })}>
                  {t('pruebas.quitar')}
                  <span className="sr-only"> {t('pruebas.opcionN', { n: i + 1 })}</span>
                </Button>
              )}
            </div>
          ))}
          <Button
            className="boton-secundario"
            onPress={() => onChange({ opciones: [...options, { valor: Math.max(-1, ...options.map((o) => o.valor)) + 1, etiqueta: '' }] })}
          >
            {t('pruebas.agregarOpcion')}
          </Button>
          {kind === 'opcion' && (
            <Checkbox className="casilla" isSelected={Boolean(item.invertido)} onChange={(v) => onChange({ invertido: v || undefined })}>
              <span className="caja" aria-hidden="true">
                <svg viewBox="0 0 18 18">
                  <polyline points="3 9.5 7.5 14 15 4.5" />
                </svg>
              </span>
              {t('pruebas.invertido')}
            </Checkbox>
          )}
        </fieldset>
      )}
      <div className="acciones">
        {onUp && (
          <Button className="boton-secundario" onPress={onUp}>
            {t('pruebas.subir')}
            <span className="sr-only"> {t('pruebas.preguntaN', { n })}</span>
          </Button>
        )}
        {onDown && (
          <Button className="boton-secundario" onPress={onDown}>
            {t('pruebas.bajar')}
            <span className="sr-only"> {t('pruebas.preguntaN', { n })}</span>
          </Button>
        )}
        {onRemove && (
          <Button className="boton-secundario" onPress={onRemove}>
            {t('pruebas.quitar')}
            <span className="sr-only"> {t('pruebas.preguntaN', { n })}</span>
          </Button>
        )}
      </div>
    </>
  )
}
