import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Checkbox } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'

import { ApiError, api } from '../api/client'
import { BackIcon } from '../app/icons'
import { canEditTemplates } from '../app/nav'
import { useMe } from '../app/session'
import { newKey, setText } from '../assessments/builder'
import { useLabel, type Text } from '../notes/label'
import { TemplateFields } from '../notes/TemplateFields'
import { fillConsent, type NoteValues, type TemplateDefinition, type TemplateField } from '../records/client'
import { Markdown } from '../records/pages/Markdown'
import { Field, Notice, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import '../ui/ui.css'
import '../notes/notes.css'
import '../assessments/assessments.css'
import { addField, addOption, forSave, retype } from './templateBuilder'
import './templates.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

const FIELD_KINDS: TemplateField['tipo'][] = ['texto_corto', 'texto_enriquecido', 'seleccion', 'si_no', 'escala', 'numero', 'fecha']
const CONSENT_KINDS = ['tratamiento', 'aviso_privacidad', 'uso_ia', 'grabacion'] as const
// Lo que el texto de ayuda muestra tal cual: i18next también usa {{ }}.
const VARIABLES = { paciente: '{{paciente}}', profesionista: '{{profesionista}}', cedula: '{{cedula}}', interpolation: { escapeValue: false } }

interface ConsentDefinition {
  clave: string
  nombre: Text
  descripcion?: Text
  tipo: (typeof CONSENT_KINDS)[number]
  texto: Text
}
type Definition = (TemplateDefinition & { descripcion?: Text }) | ConsentDefinition

interface TemplateVersionOut {
  id: number
  clave: string
  incluida: boolean
  archivada: boolean
  version: number
  fuente: string
  definicion: Definition
}

/** /plantillas/:id: el constructor de plantillas propias, como un formulario. El servidor
 * lo guarda como el mismo YAML de las incluidas. `?tipo=consentimiento` edita un consentimiento. */
export function TemplateEditor() {
  const { id = 'nueva' } = useParams()
  const [params] = useSearchParams()
  const from = params.get('desde')
  const consent = params.get('tipo') === 'consentimiento'
  const isNew = id === 'nueva'
  const sourceId = isNew ? from : id
  const q = consent ? '?tipo=consentimiento' : ''
  const loaded = useQuery({
    queryKey: ['plantilla', sourceId, q],
    queryFn: () => api<TemplateVersionOut>(`/api/plantillas/${sourceId}${q}`),
    enabled: sourceId !== null,
  })
  if (sourceId !== null && loaded.isPending) return <Skeleton />
  // `key`: al guardar una versión nueva el editor arranca de lo guardado.
  return (
    <Editor
      key={`${id}-${loaded.data?.version ?? 0}-${q}`}
      isNew={isNew}
      consent={consent}
      copyOf={from}
      current={isNew ? null : (loaded.data ?? null)}
      source={loaded.data}
    />
  )
}

function Editor({
  isNew,
  consent,
  copyOf,
  current,
  source,
}: {
  isNew: boolean
  consent: boolean
  copyOf: string | null
  current: TemplateVersionOut | null
  source?: TemplateVersionOut
}) {
  const { t, i18n } = useTranslation()
  const label = useLabel()
  // Cambia solo el idioma de la interfaz en los textos que vienen por idioma (las incluidas copiadas).
  const text = (old: Text | undefined, v: string) => setText(old, v, i18n.language)
  const me = useMe()
  const readOnly = useReadOnly()
  const client = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  // 'default' = se abrió la URL directo: no hay a dónde regresar en la app.
  const back = () =>
    location.key !== 'default' ? navigate(-1) : navigate(me.data?.rol === 'supervisor' ? '/plantillas' : '/?ajustes=plantillas')
  const q = consent ? '?tipo=consentimiento' : ''
  // Al crearla se navega a /plantillas/:id y el editor se vuelve a montar: el aviso llega por el estado.
  const [def, setDef] = useState<Definition>(() => {
    if (!source) return consent ? { clave: '', nombre: '', tipo: 'tratamiento', texto: '' } : addField({ clave: '', nombre: '', campos: [] })
    const d = structuredClone(source.definicion)
    return copyOf ? { ...d, nombre: text(d.nombre, t('plantillas.copiaDe', { nombre: label(d.nombre) })) } : d
  })
  const [values, setValues] = useState<NoteValues>({})
  const [errors, setErrors] = useState<string[]>([])
  const editable = canEditTemplates(me.data?.rol) && !readOnly && !current?.incluida

  if (!isNew && !current) return <Notice kind="error">{t('paginas.noEncontrada.texto')}</Notice>

  const note = 'campos' in def ? def : null
  const consentDef = 'texto' in def ? def : null
  const setNote = (change: (d: TemplateDefinition) => TemplateDefinition) => setDef((d) => change(d as TemplateDefinition))
  const setField = (i: number, f: TemplateField) => setNote((d) => ({ ...d, campos: d.campos.map((c, j) => (j === i ? f : c)) }))
  const moveField = (i: number, by: -1 | 1) =>
    setNote((d) => {
      const list = [...d.campos]
      ;[list[i], list[i + by]] = [list[i + by], list[i]]
      return { ...d, campos: list }
    })

  const save = async () => {
    setErrors([])
    const clave = current?.clave ?? newKey(label(def.nombre))
    const body = note ? forSave({ ...note, clave }) : { ...def, clave, descripcion: def.descripcion || undefined }
    try {
      const out = await api<TemplateVersionOut>(isNew ? `/api/plantillas${q}` : `/api/plantillas/${current!.id}/versiones${q}`, {
        method: 'POST',
        body: { definicion: body },
      })
      await client.invalidateQueries({ queryKey: ['plantillas'] })
      await client.invalidateQueries({ queryKey: ['plantilla'] })
      avisar(t('plantillas.guardada', { version: out.version }))
      if (isNew) navigate(`/plantillas/${out.id}${q}`, { replace: true })
    } catch (e) {
      const found = e instanceof ApiError ? (e.extra.errores as { mensaje: string }[] | undefined) : undefined
      setErrors(found?.map((x) => x.mensaje) ?? [])
      avisarError(found ? t('mensajes.revisaErrores') : mensajeError(e, t))
    }
  }

  const archive = async (archivada: boolean) => {
    await api(`/api/plantillas/${current!.id}${q}`, { method: 'PATCH', body: { archivada } })
    await client.invalidateQueries({ queryKey: ['plantillas'] })
    await client.invalidateQueries({ queryKey: ['plantilla'] })
    avisar(t(archivada ? 'mensajes.archivada' : 'mensajes.restaurada'))
  }

  // En la vista previa, lo que aún no tiene etiqueta se llama «Campo N»: sin nombre no se puede leer.
  const preview = (d: TemplateDefinition): TemplateDefinition => ({
    ...forSave(d),
    campos: forSave(d).campos.map((f, i) => ({
      ...f,
      etiqueta: label(f.etiqueta) ? f.etiqueta : t('plantillas.campoN', { n: i + 1 }),
      opciones: f.opciones?.map((o, j) => (label(o.etiqueta) ? o : { ...o, etiqueta: t('pruebas.opcionN', { n: j + 1 }) })),
    })),
  })

  const yaml = current && (
    <details className="fuente">
      <summary>{t('plantillas.verYaml')}</summary>
      <pre>{current.fuente}</pre>
    </details>
  )

  return (
    <section aria-labelledby="titulo">
      <div className="encabezado">
        <div>
          <Button className="volver-texto" onPress={back}>
            <BackIcon />
            {t('plantillas.volver')}
          </Button>
          <h1 id="titulo">{isNew ? t('plantillas.nueva') : label(def.nombre) || t('plantillas.editar')}</h1>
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
          {t('plantillas.incluidaTexto')}{' '}
          {canEditTemplates(me.data?.rol) && !readOnly && (
            <Link to={`/plantillas/nueva?desde=${current.id}${consent ? '&tipo=consentimiento' : ''}`}>{t('plantillas.copiar')}</Link>
          )}
        </Notice>
      )}
      <div className="editor-plantilla">
        {editable ? (
          <form className="form constructor" onSubmit={(e) => e.preventDefault()}>
            <p className="detalle">{t('plantillas.ayudaConstructor')}</p>
            <Field label={t('plantillas.nombre')} value={label(def.nombre)} onChange={(v) => setDef((d) => ({ ...d, nombre: text(d.nombre, v) }))} isRequired />
            <Field
              label={t('plantillas.descripcion')}
              value={label(def.descripcion)}
              onChange={(v) => setDef((d) => ({ ...d, descripcion: text(d.descripcion, v) }))}
            />
            {consentDef && (
              <>
                <div className="campo">
                  <label htmlFor="consentimiento-tipo">{t('plantillas.tipo')}</label>
                  <select
                    id="consentimiento-tipo"
                    value={consentDef.tipo}
                    onChange={(e) => setDef((d) => ({ ...d, tipo: e.target.value as ConsentDefinition['tipo'] }))}
                  >
                    {CONSENT_KINDS.map((k) => (
                      <option key={k} value={k}>
                        {t(`expediente.consentimientos.tipos.${k}`)}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="campo">
                  <label htmlFor="consentimiento-texto">{t('plantillas.texto')}</label>
                  <p className="ayuda" id="consentimiento-texto-ayuda">
                    {t('plantillas.textoAyuda', VARIABLES)}
                  </p>
                  <textarea
                    id="consentimiento-texto"
                    aria-describedby="consentimiento-texto-ayuda"
                    rows={16}
                    required
                    value={label(consentDef.texto)}
                    onChange={(e) => setDef((d) => ({ ...d, texto: text((d as ConsentDefinition).texto, e.target.value) }))}
                  />
                </div>
              </>
            )}
            {note && (
              <>
                <h2 className="seccion-titulo">{t('plantillas.campos')}</h2>
                <ol className="preguntas">
                  {note.campos.map((field, i) => (
                    <li key={field.id} className="pregunta">
                      <FieldEditor
                        field={field}
                        n={i + 1}
                        onChange={(f) => setField(i, f)}
                        onUp={i > 0 ? () => moveField(i, -1) : undefined}
                        onDown={i < note.campos.length - 1 ? () => moveField(i, 1) : undefined}
                        onRemove={note.campos.length > 1 ? () => setNote((d) => ({ ...d, campos: d.campos.filter((_, j) => j !== i) })) : undefined}
                      />
                    </li>
                  ))}
                </ol>
                <Button className="boton-secundario" onPress={() => setNote(addField)}>
                  {t('plantillas.agregarCampo')}
                </Button>
              </>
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
                {isNew ? t('plantillas.crear') : t('plantillas.guardarVersion')}
              </Button>
              <Button className="boton-secundario" onPress={back}>
                {t('app.cancelar')}
              </Button>
              {current && (
                <Button className="boton-secundario" onPress={() => void archive(!current.archivada)}>
                  {current.archivada ? t('plantillas.reactivar') : t('plantillas.archivar')}
                </Button>
              )}
            </div>
          </form>
        ) : (
          yaml
        )}
        <section className="vista-previa" aria-labelledby="previa-titulo">
          <h2 className="seccion-titulo" id="previa-titulo">
            {t('plantillas.vistaPrevia')}
          </h2>
          <p className="detalle">{t('plantillas.vistaPreviaTexto')}</p>
          {consentDef && (
            <div className="consentimiento">
              <Markdown
                source={fillConsent(label(consentDef.texto), {
                  paciente: t('plantillas.pacienteEjemplo'),
                  profesionista: me.data?.nombre ?? '',
                  cedula: me.data?.cedula ?? '',
                })}
              />
            </div>
          )}
          {note && (
            <form className="form campos-nota" onSubmit={(e) => e.preventDefault()}>
              {/* Solo para ver cómo queda: no guarda nada. */}
              <TemplateFields definition={preview(note)} values={values} onChange={(f, v) => setValues((old) => ({ ...old, [f]: v }))} editable />
            </form>
          )}
        </section>
      </div>
      {editable && yaml}
    </section>
  )
}

/** Un número opcional: vacío es «sin valor». */
const num = (v: string) => (v.trim() === '' ? undefined : Number(v))

function FieldEditor({
  field,
  n,
  onChange,
  onUp,
  onDown,
  onRemove,
}: {
  field: TemplateField
  n: number
  onChange: (f: TemplateField) => void
  onUp?: () => void
  onDown?: () => void
  onRemove?: () => void
}) {
  const { t, i18n } = useTranslation()
  const label = useLabel()
  const text = (old: Text | undefined, v: string) => setText(old, v, i18n.language)
  const set = (c: Partial<TemplateField>) => onChange({ ...field, ...c })
  const options = field.opciones ?? []
  const name = t('plantillas.campoN', { n })
  const numberField = (key: 'min' | 'max' | 'al_menos' | 'a_lo_mas', title: string, required = false) => {
    const value = key === 'min' || key === 'max' ? field[key] : field.alerta?.[key]
    return (
      <Field
        label={title}
        type="number"
        value={value === undefined ? '' : String(value)}
        onChange={(v) => set(key === 'min' || key === 'max' ? { [key]: num(v) } : { alerta: { ...field.alerta, [key]: num(v) } })}
        isRequired={required}
      />
    )
  }
  return (
    <>
      <div className="fila-corte">
        <Field label={name} value={label(field.etiqueta)} onChange={(v) => set({ etiqueta: text(field.etiqueta, v) })} isRequired />
        <div className="campo">
          <label htmlFor={`tipo-${field.id}`}>{t('plantillas.tipoCampo')}</label>
          <select id={`tipo-${field.id}`} value={field.tipo} onChange={(e) => onChange(retype(field, e.target.value as TemplateField['tipo']))}>
            {FIELD_KINDS.map((k) => (
              <option key={k} value={k}>
                {t(`plantillas.tiposCampo.${k}`)}
              </option>
            ))}
          </select>
        </div>
      </div>
      <p className="detalle">{t('plantillas.idCampo', { id: field.id })}</p>
      <Field label={t('plantillas.ayuda')} value={label(field.ayuda)} onChange={(v) => set({ ayuda: text(field.ayuda, v) })} />
      <Checkbox className="casilla" isSelected={Boolean(field.obligatorio)} onChange={(v) => set({ obligatorio: v })}>
        <Tick />
        {t('plantillas.obligatorio')}
      </Checkbox>

      {field.tipo === 'seleccion' && (
        <fieldset className="opciones-pregunta">
          <legend>{t('pruebas.opciones')}</legend>
          {options.map((o, i) => (
            <div key={o.valor} className="fila-corte">
              <Field
                label={t('pruebas.opcionN', { n: i + 1 })}
                value={label(o.etiqueta)}
                onChange={(v) => set({ opciones: options.map((x, j) => (j === i ? { ...x, etiqueta: text(x.etiqueta, v) } : x)) })}
              />
              {options.length > 1 && (
                <Button className="boton-secundario" onPress={() => set({ opciones: options.filter((_, j) => j !== i) })}>
                  {t('pruebas.quitar')}
                  <span className="sr-only"> {t('pruebas.opcionN', { n: i + 1 })}</span>
                </Button>
              )}
            </div>
          ))}
          <Button className="boton-secundario" onPress={() => onChange(addOption(field))}>
            {t('pruebas.agregarOpcion')}
          </Button>
          <div className="campo">
            <label htmlFor={`alerta-${field.id}`}>{t('plantillas.alertaOpcion')}</label>
            <select
              id={`alerta-${field.id}`}
              value={String(field.alerta?.igual ?? '')}
              onChange={(e) => set({ alerta: e.target.value ? { igual: e.target.value } : undefined })}
            >
              <option value="">{t('plantillas.sinAlerta')}</option>
              {options.map((o, i) => (
                <option key={o.valor} value={o.valor}>
                  {label(o.etiqueta) || t('pruebas.opcionN', { n: i + 1 })}
                </option>
              ))}
            </select>
          </div>
        </fieldset>
      )}

      {field.tipo === 'si_no' && (
        <Checkbox className="casilla" isSelected={field.alerta?.igual === true} onChange={(v) => set({ alerta: v ? { igual: true } : undefined })}>
          <Tick />
          {t('plantillas.alertaSi')}
        </Checkbox>
      )}

      {(field.tipo === 'escala' || field.tipo === 'numero') && (
        <div className="fila-corte">
          {numberField('min', t('plantillas.minimo'), field.tipo === 'escala')}
          {numberField('max', t('plantillas.maximo'), field.tipo === 'escala')}
          {numberField('al_menos', t('plantillas.alertaAlMenos'))}
          {numberField('a_lo_mas', t('plantillas.alertaALoMas'))}
        </div>
      )}

      <div className="acciones">
        {onUp && (
          <Button className="boton-secundario" onPress={onUp}>
            {t('pruebas.subir')}
            <span className="sr-only"> {name}</span>
          </Button>
        )}
        {onDown && (
          <Button className="boton-secundario" onPress={onDown}>
            {t('pruebas.bajar')}
            <span className="sr-only"> {name}</span>
          </Button>
        )}
        {onRemove && (
          <Button className="boton-secundario" onPress={onRemove}>
            {t('pruebas.quitar')}
            <span className="sr-only"> {name}</span>
          </Button>
        )}
      </div>
    </>
  )
}

function Tick() {
  return (
    <span className="caja" aria-hidden="true">
      <svg viewBox="0 0 18 18">
        <polyline points="3 9.5 7.5 14 15 4.5" />
      </svg>
    </span>
  )
}
