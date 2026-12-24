import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Button,
  ColorArea,
  ColorField,
  ColorPicker,
  ColorSlider,
  ColorSwatch,
  ColorSwatchPicker,
  ColorSwatchPickerItem,
  ColorThumb,
  DialogTrigger,
  Input,
  Label,
  Popover,
  Radio,
  RadioGroup,
  SliderTrack,
} from 'react-aria-components'

import { api } from '../api/client'
import { keyring } from '../crypto/keyring'
import { PencilIcon } from '../app/icons'
import { useMe } from '../app/session'
import { formatDateTime } from '../ui/format'
import { DateInput, Empty, MenuSelect, Notice, Skeleton, TimeInput } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import { useLabel } from '../notes/label'
import { testsQuery } from '../assessments/types'
import '../ui/ui.css'
import './agenda.css'
import { MODALITY, type AppointmentType, type Org, bookingUrl, useOrg, useTherapists, useTypes } from './data'
import { exceptionBody } from './dates'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface Rule {
  dia: number
  desde: string
  hasta: string
}
interface Availability {
  reglas: Rule[]
  excepciones: { id: number; desde: string; hasta: string; tipo: 'bloqueo' | 'extra' }[]
  descanso: number
  festivos: boolean
}

/** Tonos del mismo mundo que el muro y el ocre; el backend acepta cualquier #RRGGBB. */
const PALETTE = {
  morado: '#6a3fb0',
  lila: '#8a63cf',
  ocre: '#c8962e',
  verde: '#2d6a3e',
  azul: '#3f5f8f',
  terracota: '#b5532f',
  rosa: '#a8467a',
  gris: '#6b6475',
}

const BLANK_EXC = { tipo: 'bloqueo', desdeFecha: '', desdeHora: '', hastaFecha: '', hastaHora: '', todoElDia: false, rango: false }

/** Horario (sección de la configuración): mi horario, días libres y el enlace de calendario. */
export function ScheduleSettings() {
  const { t } = useTranslation()
  const me = useMe()
  const therapists = useTherapists()
  const myId = keyring.current()?.userId
  const [chosen, setChosen] = useState<number | null>(null)
  const whom = chosen ?? (therapists.data?.some((x) => x.id === myId) ? myId : therapists.data?.[0]?.id)

  return (
    <section aria-labelledby="titulo-horario" className="ajustes-agenda">
      <h1 id="titulo-horario">{t('agenda.horario')}</h1>
      {me.data?.rol === 'admin' && (therapists.data?.length ?? 0) > 1 && (
        <div className="campo campo-angosto">
          <label htmlFor="horario-de">{t('agenda.horarioDe')}</label>
          <select id="horario-de" value={whom ?? ''} onChange={(e) => setChosen(Number(e.target.value))}>
            {therapists.data?.map((x) => (
              <option key={x.id} value={x.id}>
                {x.nombre}
              </option>
            ))}
          </select>
        </div>
      )}
      {whom !== undefined && <Hours key={whom} therapist={whom} />}
      <CalendarLink />
    </section>
  )
}

/** Tipos de cita (sección de la configuración, solo admin). */
export function AppointmentTypes() {
  const { t } = useTranslation()
  return (
    <section aria-labelledby="titulo-tipos" className="ajustes-agenda">
      <h1 id="titulo-tipos">{t('agenda.tipos')}</h1>
      <Types />
    </section>
  )
}

/** Página de reservas (sección de la configuración, solo admin): dirección pública y sus reglas. */
export function BookingSettings() {
  const { t } = useTranslation()
  return (
    <section aria-labelledby="titulo-reservas" className="ajustes-agenda">
      <h1 id="titulo-reservas">{t('agenda.reservas.titulo')}</h1>
      <BookingAddress />
    </section>
  )
}

function Hours({ therapist }: { therapist: number }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const readOnly = useReadOnly()
  const key = ['disponibilidad', therapist]
  const data = useQuery({ queryKey: key, queryFn: () => api<Availability>(`/api/agenda/disponibilidad/${therapist}`) })
  const [rules, setRules] = useState<Rule[] | null>(null)
  const [rest, setRest] = useState<string | null>(null)
  const [holidays, setHolidays] = useState<boolean | null>(null)
  const [exc, setExc] = useState(BLANK_EXC)
  const [adding, setAdding] = useState(false)
  const days = t('agenda.dias', { returnObjects: true }) as string[]
  const allDay = exc.tipo === 'bloqueo' && exc.todoElDia
  const tz = useOrg().data?.zona_horaria

  if (data.isPending) return <Skeleton />
  if (!data.data) return <Notice kind="error">{t('app.error')}</Notice>
  const shown = rules ?? data.data.reglas.map((r) => ({ ...r, desde: r.desde.slice(0, 5), hasta: r.hasta.slice(0, 5) }))
  const restShown = rest ?? String(data.data.descanso)
  const holidaysShown = holidays ?? data.data.festivos
  const edit = (i: number, change: Partial<Rule>) => setRules(shown.map((r, j) => (j === i ? { ...r, ...change } : r)))

  const save = async () => {
    try {
      await api(`/api/agenda/disponibilidad/${therapist}`, { method: 'PUT', body: { reglas: shown, descanso: Number(restShown), festivos: holidaysShown } })
      await client.invalidateQueries({ queryKey: key })
      setRules(null)
      setRest(null)
      setHolidays(null)
      avisar(t('agenda.horarioGuardado'))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }
  const addException = async () => {
    try {
      await api(`/api/agenda/disponibilidad/${therapist}/excepciones`, { method: 'POST', body: exceptionBody(exc) })
      setExc(BLANK_EXC)
      setAdding(false)
      await client.invalidateQueries({ queryKey: key })
      avisar(t('mensajes.excepcionAgregada'))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }
  const removeException = async (id: number) => {
    try {
      await api(`/api/agenda/disponibilidad/${therapist}/excepciones/${id}`, { method: 'DELETE' })
      await client.invalidateQueries({ queryKey: key })
      avisar(t('mensajes.excepcionQuitada'))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <>
      <p className="detalle">{t('agenda.horarioTexto')}</p>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        {shown.length === 0 && <Empty>{t('agenda.sinHorario')}</Empty>}
        {shown.length > 0 && (
          <div className="reglas-encabezado" aria-hidden="true">
            <span>{t('agenda.dia')}</span>
            <span>{t('agenda.desde')}</span>
            <span>{t('agenda.hasta')}</span>
          </div>
        )}
        <ul className="reglas">
          {shown.map((r, i) => (
            <li key={i}>
              <div className="campo">
                <label htmlFor={`dia-${i}`} className="sr-only">
                  {t('agenda.dia')}
                </label>
                <select id={`dia-${i}`} value={r.dia} disabled={readOnly} onChange={(e) => edit(i, { dia: Number(e.target.value) })}>
                  {days.map((d, n) => (
                    <option key={n} value={n}>
                      {d}
                    </option>
                  ))}
                </select>
              </div>
              <TimeInput hideLabel label={t('agenda.desde')} isRequired isReadOnly={readOnly} value={r.desde} onChange={(v) => edit(i, { desde: v })} />
              <TimeInput hideLabel label={t('agenda.hasta')} isRequired isReadOnly={readOnly} value={r.hasta} onChange={(v) => edit(i, { hasta: v })} />
              {!readOnly && (
                <button type="button" className="boton-texto" onClick={() => setRules(shown.filter((_, j) => j !== i))}>
                  {t('agenda.quitar')}
                  <span className="sr-only"> {t('agenda.reglaN', { dia: days[r.dia], desde: r.desde, hasta: r.hasta })}</span>
                </button>
              )}
            </li>
          ))}
        </ul>
        {!readOnly && (
          <div className="pie-horario">
            <button
              type="button"
              className="boton-secundario"
              onClick={() => {
                const last = shown[shown.length - 1]
                setRules([...shown, { dia: last ? (last.dia + 1) % 7 : 0, desde: last?.desde ?? '09:00', hasta: last?.hasta ?? '18:00' }])
              }}
            >
              {t('agenda.agregarHorario')}
            </button>
            <div className="campo-en-linea">
              <label htmlFor="descanso">{t('agenda.descanso')}</label>
              <input id="descanso" type="number" min={0} max={120} step={5} value={restShown} onChange={(e) => setRest(e.target.value)} />
            </div>
            <label className="casilla-simple">
              <input type="checkbox" checked={holidaysShown} onChange={(e) => setHolidays(e.target.checked)} /> {t('agenda.trabajoFestivos')}
            </label>
            <button type="submit" className="boton">
              {t('agenda.guardarHorario')}
            </button>
          </div>
        )}
      </form>

      <h2 className="seccion-titulo">{t('agenda.excepciones')}</h2>
      <p className="detalle">{t('agenda.excepcionesTexto')}</p>
      {data.data.excepciones.length > 0 && (
        <div className="lista-scroll" role="region" tabIndex={0} aria-label={t('agenda.excepciones')}>
          <ul className="lista-excepciones">
            {data.data.excepciones.map((x) => (
              <li key={x.id}>
                <strong>{t(`agenda.tiposExcepcion.${x.tipo}`)}</strong>
                <span className="detalle">
                  {formatDateTime(x.desde, tz)} – {formatDateTime(x.hasta, tz)}
                </span>
                {!readOnly && (
                  <button type="button" className="boton-texto" onClick={() => void removeException(x.id)}>
                    {t('agenda.quitar')}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!readOnly && !adding && (
        <div className="acciones">
          <button type="button" className="boton-secundario" onClick={() => setAdding(true)}>
            {t('agenda.nuevaExcepcion')}
          </button>
        </div>
      )}
      {!readOnly && adding && (
        <form
          className="form forma-excepcion"
          onSubmit={(e) => {
            e.preventDefault()
            void addException()
          }}
        >
          <MenuSelect
            label={t('agenda.tipoExcepcion')}
            value={exc.tipo}
            options={[
              { id: 'bloqueo', label: t('agenda.tiposExcepcion.bloqueo') },
              { id: 'extra', label: t('agenda.tiposExcepcion.extra') },
            ]}
            onChange={(tipo) => setExc({ ...exc, tipo })}
          />
          <RadioGroup className="campo opciones opciones-en-linea" value={exc.rango ? 'rango' : 'dia'} onChange={(v) => setExc({ ...exc, rango: v === 'rango' })}>
            <Label className="etiqueta-campo">{t('agenda.duracionExcepcion')}</Label>
            <Radio value="dia">{t('agenda.unDia')}</Radio>
            <Radio value="rango">{t('agenda.variosDias')}</Radio>
          </RadioGroup>
          {exc.tipo === 'bloqueo' && (
            <label className="casilla-simple">
              <input type="checkbox" checked={exc.todoElDia} onChange={(e) => setExc({ ...exc, todoElDia: e.target.checked })} /> {t('agenda.todoElDia')}
            </label>
          )}
          <div className="fila-excepcion">
            <DateInput
              label={exc.rango ? t('agenda.fechaDesde') : t('agenda.fecha')}
              isRequired
              value={exc.desdeFecha}
              // Al pasar a varios días, «hasta» parte de la fecha de «desde».
              onChange={(v) => setExc({ ...exc, desdeFecha: v, hastaFecha: exc.hastaFecha || v })}
            />
            {!allDay && <TimeInput label={t('agenda.horaDesde')} isRequired value={exc.desdeHora} onChange={(v) => setExc({ ...exc, desdeHora: v })} />}
            {!allDay && !exc.rango && <TimeInput label={t('agenda.horaHasta')} isRequired value={exc.hastaHora} onChange={(v) => setExc({ ...exc, hastaHora: v })} />}
          </div>
          {exc.rango && (
            <div className="fila-excepcion">
              <DateInput label={t('agenda.fechaHasta')} isRequired value={exc.hastaFecha} onChange={(v) => setExc({ ...exc, hastaFecha: v })} />
              {!allDay && <TimeInput label={t('agenda.horaHasta')} isRequired value={exc.hastaHora} onChange={(v) => setExc({ ...exc, hastaHora: v })} />}
            </div>
          )}
          <div className="acciones">
            <button type="submit" className="boton-secundario">
              {t('agenda.agregarExcepcion')}
            </button>
            <button
              type="button"
              className="boton-texto"
              onClick={() => {
                setExc(BLANK_EXC)
                setAdding(false)
              }}
            >
              {t('app.cancelar')}
            </button>
          </div>
        </form>
      )}
    </>
  )
}

/** La página pública de reserva (fase 10a): con dirección, ofrece los tipos marcados. */
function BookingAddress() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const readOnly = useReadOnly()
  const org = useOrg()
  const [draft, setDraft] = useState<string | null>(null)
  if (!org.data) return null
  const value = draft ?? org.data.reservas
  const url = org.data.reservas && bookingUrl(org.data)

  const save = async (reservas: string) => {
    try {
      await api('/api/org', { method: 'PATCH', body: { reservas } })
      await client.invalidateQueries({ queryKey: ['org'] })
      setDraft(null)
      avisar(reservas ? t('agenda.reservas.guardada') : t('agenda.reservas.apagada'))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <>
      <p className="detalle">{t('agenda.reservas.texto')}</p>
      {url && (
        <p>
          {t('agenda.reservas.link')}{' '}
          <a href={url} target="_blank" rel="noreferrer">
            {url}
          </a>
        </p>
      )}
      {url && (
        <>
          <p className="detalle" id="reservas-codigo-ayuda">
            {t('agenda.reservas.incrustar')}
          </p>
          {/* Fase 10c: el sitio pone el script y el elemento; solo funciona en los dominios autorizados. */}
          <pre className="reservas-codigo" aria-describedby="reservas-codigo-ayuda" tabIndex={0}>
            {`<script src="${new URL(url).origin}/monali-booking.js" defer></script>\n<monali-booking direccion="${org.data.reservas}"></monali-booking>`}
          </pre>
        </>
      )}
      {!readOnly && (
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault()
            void save(value.trim())
          }}
        >
          <div className="campo campo-angosto">
            <label htmlFor="reservas">{t('agenda.reservas.direccion')}</label>
            <input id="reservas" value={value} aria-describedby="reservas-ayuda" onChange={(e) => setDraft(e.target.value)} />
            <p className="detalle" id="reservas-ayuda">
              {t('agenda.reservas.ayuda')}
            </p>
          </div>
          <div className="acciones">
            <button type="submit" className="boton">
              {t('agenda.reservas.guardar')}
            </button>
            {org.data.reservas && (
              <button type="button" className="boton-secundario" onClick={() => void save('')}>
                {t('agenda.reservas.apagar')}
              </button>
            )}
          </div>
        </form>
      )}
      {org.data.reservas && <BookingRules key={org.data.reservas} org={org.data} />}
    </>
  )
}

/** Política de cancelación, dominios del widget y reto ALTCHA (fase 10b). */
function BookingRules({ org }: { org: Org }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const readOnly = useReadOnly()
  const [hours, setHours] = useState(String(org.cancelacion_horas))
  const [origins, setOrigins] = useState(org.dominios.join('\n'))
  const [altcha, setAltcha] = useState(org.altcha)
  const [months, setMonths] = useState(String(org.reservas_meses))

  const save = async () => {
    try {
      const dominios = origins.split('\n').map((x) => x.trim()).filter(Boolean)
      await api('/api/org', { method: 'PATCH', body: { cancelacion_horas: Number(hours), reservas_meses: Number(months), dominios, altcha } })
      await client.invalidateQueries({ queryKey: ['org'] })
      avisar(t('agenda.reservas.reglasGuardadas'))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <form
      className="form"
      onSubmit={(e) => {
        e.preventDefault()
        void save()
      }}
    >
      <fieldset disabled={readOnly}>
        <legend>{t('agenda.reservas.reglas')}</legend>
        <div className="campo campo-angosto">
          <label htmlFor="reservas-horas">{t('agenda.reservas.horas')}</label>
          <input id="reservas-horas" type="number" min={0} max={720} value={hours} aria-describedby="reservas-horas-ayuda" onChange={(e) => setHours(e.target.value)} />
          <p className="detalle" id="reservas-horas-ayuda">
            {t('agenda.reservas.horasAyuda')}
          </p>
        </div>
        <div className="campo campo-angosto">
          <label htmlFor="reservas-meses">{t('agenda.reservas.meses')}</label>
          <input id="reservas-meses" type="number" min={1} max={24} value={months} aria-describedby="reservas-meses-ayuda" onChange={(e) => setMonths(e.target.value)} />
          <p className="detalle" id="reservas-meses-ayuda">
            {t('agenda.reservas.mesesAyuda')}
          </p>
        </div>
        <div className="campo">
          <label htmlFor="reservas-dominios">{t('agenda.reservas.dominios')}</label>
          <textarea id="reservas-dominios" rows={3} value={origins} aria-describedby="reservas-dominios-ayuda" onChange={(e) => setOrigins(e.target.value)} />
          <p className="detalle" id="reservas-dominios-ayuda">
            {t('agenda.reservas.dominiosAyuda')}
          </p>
        </div>
        <label className="casilla-simple">
          <input type="checkbox" checked={altcha} onChange={(e) => setAltcha(e.target.checked)} /> {t('agenda.reservas.altcha')}
        </label>
        <p className="detalle">{t('agenda.reservas.altchaAyuda')}</p>
        {!readOnly && (
          <div className="acciones">
            <button type="submit" className="boton">
              {t('agenda.reservas.guardarReglas')}
            </button>
          </div>
        )}
      </fieldset>
    </form>
  )
}

function Types() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const readOnly = useReadOnly()
  const types = useTypes()
  const label = useLabel()
  const tests = useQuery(testsQuery)
  const testName = new Map(tests.data?.map((x) => [x.id, label(x.nombre)]))
  const blank = { nombre: '', duracion: '50', precio: '', color: PALETTE.morado, modalidad: 'presencial', prueba: '', reservable: false, activo: true }
  const [draft, setDraft] = useState(blank)
  // null: sin formulario; 'nuevo': alta; un tipo: edición (la tabla solo se lee).
  const [editing, setEditing] = useState<AppointmentType | 'nuevo' | null>(null)
  const testOf = (prueba: number | null) => (prueba === null ? t('agenda.sinPrueba') : (testName.get(prueba) ?? t('agenda.pruebaArchivada')))

  const close = () => {
    setDraft(blank)
    setEditing(null)
  }
  const open = (x: AppointmentType) => {
    const { nombre, precio, color, modalidad, reservable, activo } = x
    setDraft({ nombre, precio, color, modalidad, reservable, activo, duracion: String(x.duracion), prueba: x.prueba === null ? '' : String(x.prueba) })
    setEditing(x)
  }
  const save = async () => {
    const prueba = draft.prueba ? Number(draft.prueba) : null
    const body = { ...draft, duracion: Number(draft.duracion), precio: draft.precio || '0', prueba }
    try {
      if (editing === 'nuevo') await api('/api/agenda/tipos', { method: 'POST', body })
      else if (editing) {
        // Una prueba archivada se rechaza: solo se manda si cambió (undefined no viaja en el JSON).
        await api(`/api/agenda/tipos/${editing.id}`, { method: 'PATCH', body: { ...body, prueba: prueba === editing.prueba ? undefined : prueba } })
      }
      avisar(t(editing === 'nuevo' ? 'mensajes.tipoCreado' : 'mensajes.cambiosGuardados'))
      close()
      await client.invalidateQueries({ queryKey: ['tipos'] })
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <>
      {types.data?.length === 0 && <Empty>{t('agenda.sinTiposAdmin')}</Empty>}
      {types.data && types.data.length > 0 && (
        <div className="tabla-desplazable" role="region" aria-label={t('agenda.tipos')} tabIndex={0}>
          <table className="tabla">
            <thead>
              <tr>
                <th scope="col">{t('agenda.nombre')}</th>
                <th scope="col">{t('agenda.duracion')}</th>
                <th scope="col">{t('agenda.precio')}</th>
                <th scope="col">{t('agenda.modalidad')}</th>
                <th scope="col">{t('agenda.pruebaDelTipo')}</th>
                <th scope="col">{t('agenda.reservable')}</th>
                <th scope="col">{t('agenda.activo')}</th>
                {!readOnly && (
                  <th scope="col">
                    <span className="sr-only">{t('agenda.columnaEditar')}</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {types.data.map((x) => (
                <tr key={x.id}>
                  <td>
                    <span className="muestra" style={{ background: x.color }} aria-hidden="true" /> {x.nombre}
                  </td>
                  <td>{t('agenda.minutos', { n: x.duracion })}</td>
                  <td>
                    {x.precio} {x.moneda}
                  </td>
                  <td>{t(MODALITY[x.modalidad])}</td>
                  <td>{testOf(x.prueba)}</td>
                  <td>{x.reservable ? t('nota.si') : t('nota.no')}</td>
                  <td>{x.activo ? t('nota.si') : t('nota.no')}</td>
                  {!readOnly && (
                    <td>
                      <button type="button" className="boton-icono" aria-label={t('agenda.editarTipoDe', { tipo: x.nombre })} title={t('agenda.editarTipoDe', { tipo: x.nombre })} onClick={() => open(x)}>
                        <PencilIcon />
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!readOnly && editing === null && (
        <button type="button" className="boton" onClick={() => setEditing('nuevo')}>
          {t('agenda.nuevoTipo')}
        </button>
      )}
      {!readOnly && editing !== null && (
        <form
          className="form forma-tipo"
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <fieldset>
            <legend>{editing === 'nuevo' ? t('agenda.nuevoTipo') : t('agenda.editarTipo')}</legend>
            <div className="campo">
              <label htmlFor="tipo-nombre">{t('agenda.nombre')}</label>
              <input id="tipo-nombre" required value={draft.nombre} onChange={(e) => setDraft({ ...draft, nombre: e.target.value })} />
            </div>
            <div className="campo">
              <label htmlFor="tipo-duracion">{t('agenda.duracionMin')}</label>
              <input id="tipo-duracion" type="number" min={5} max={480} required value={draft.duracion} onChange={(e) => setDraft({ ...draft, duracion: e.target.value })} />
            </div>
            <div className="campo">
              <label htmlFor="tipo-precio">{t('agenda.precio')}</label>
              <input id="tipo-precio" type="number" min={0} step="0.01" value={draft.precio} onChange={(e) => setDraft({ ...draft, precio: e.target.value })} />
            </div>
            <ColorChoice value={draft.color} onChange={(color) => setDraft({ ...draft, color })} />
            <div className="campo">
              <label htmlFor="tipo-modalidad">{t('agenda.modalidad')}</label>
              <select id="tipo-modalidad" value={draft.modalidad} onChange={(e) => setDraft({ ...draft, modalidad: e.target.value })}>
                <option value="presencial">{t('agenda.presencial')}</option>
                <option value="en_linea">{t('agenda.enLinea')}</option>
                <option value="ambas">{t('agenda.ambas')}</option>
              </select>
            </div>
            <div className="campo">
              <label htmlFor="tipo-prueba">{t('agenda.pruebaDelTipo')}</label>
              <select id="tipo-prueba" value={draft.prueba} onChange={(e) => setDraft({ ...draft, prueba: e.target.value })}>
                <option value="">{t('agenda.sinPrueba')}</option>
                {/* Una prueba archivada ya no se ofrece, pero el tipo la sigue teniendo hasta cambiarla. */}
                {draft.prueba && !testName.has(Number(draft.prueba)) && <option value={draft.prueba}>{t('agenda.pruebaArchivada')}</option>}
                {tests.data?.map((x) => (
                  <option key={x.id} value={x.id}>
                    {label(x.nombre)}
                  </option>
                ))}
              </select>
            </div>
            <div className="casillas-tipo">
              <label className="casilla-simple">
                <input type="checkbox" checked={draft.reservable} onChange={(e) => setDraft({ ...draft, reservable: e.target.checked })} /> {t('agenda.reservable')}
              </label>
              {editing !== 'nuevo' && (
                <label className="casilla-simple">
                  <input type="checkbox" checked={draft.activo} onChange={(e) => setDraft({ ...draft, activo: e.target.checked })} /> {t('agenda.activo')}
                </label>
              )}
            </div>
            <div className="acciones-tipo">
              <button type="submit" className="boton">
                {editing === 'nuevo' ? t('agenda.agregarTipo') : t('agenda.guardarTipo')}
              </button>
              <button type="button" className="boton-secundario" onClick={close}>
                {t('app.cancelar')}
              </button>
            </div>
          </fieldset>
        </form>
      )}
    </>
  )
}

/** Selector de color propio: la ventana nativa la pinta el sistema operativo y no sigue el tema. */
function ColorChoice({ value, onChange }: { value: string; onChange: (hex: string) => void }) {
  const { t } = useTranslation()
  return (
    <ColorPicker value={value} onChange={(c) => onChange(c.toString('hex'))}>
      <div className="campo">
        <span className="etiqueta-campo" id="tipo-color-etiqueta">
          {t('agenda.color')}
        </span>
        <DialogTrigger>
          <Button className="disparador-color" aria-labelledby="tipo-color-etiqueta tipo-color-valor">
            <ColorSwatch className="muestra-color" />
            <span id="tipo-color-valor">{value.toUpperCase()}</span>
          </Button>
          {/* Sin Dialog adentro: así el Popover mismo es el diálogo y axe no lo ve fuera de una región. */}
          <Popover className="ventana-color" placement="bottom start" aria-labelledby="tipo-color-etiqueta">
            <div className="ventana-color-cuerpo">
              <ColorArea className="area-color" colorSpace="hsb" xChannel="saturation" yChannel="brightness" aria-label={t('agenda.elegirColor')}>
                <ColorThumb className="pulgar-color" />
              </ColorArea>
              <ColorSlider className="barra-tono" colorSpace="hsb" channel="hue" aria-label={t('agenda.tono')}>
                <SliderTrack className="pista-tono">
                  <ColorThumb className="pulgar-color" />
                </SliderTrack>
              </ColorSlider>
              <ColorSwatchPicker className="atajos-color" aria-label={t('agenda.color')}>
                {Object.entries(PALETTE).map(([name, hex]) => (
                  <ColorSwatchPickerItem key={hex} color={hex} className="atajo-color">
                    <ColorSwatch className="muestra-color" colorName={t(`agenda.colores.${name}`)} />
                  </ColorSwatchPickerItem>
                ))}
              </ColorSwatchPicker>
              <ColorField className="campo campo-hex">
                <Label>{t('agenda.hex')}</Label>
                <Input />
              </ColorField>
            </div>
          </Popover>
        </DialogTrigger>
      </div>
    </ColorPicker>
  )
}

function CalendarLink() {
  const { t } = useTranslation()
  const readOnly = useReadOnly()
  const [url, setUrl] = useState('')

  const create = async () => {
    setUrl((await api<{ url: string }>('/api/agenda/ical', { method: 'POST' })).url)
    avisar(t('mensajes.icalCreado'))
  }
  const revoke = async () => {
    await api('/api/agenda/ical', { method: 'DELETE' })
    setUrl('')
    avisar(t('agenda.icalRevocado'))
  }

  return (
    <>
      <h2 className="seccion-titulo">{t('agenda.ical')}</h2>
      <p className="detalle">{t('agenda.icalTexto')}</p>
      {url && (
        <div className="aviso-ical">
          <p>{t('agenda.icalUnaVez')}</p>
          <label htmlFor="ical-url">{t('agenda.icalEnlace')}</label>
          <input id="ical-url" readOnly value={url} onFocus={(e) => e.target.select()} />
          <button type="button" className="boton-secundario" onClick={() => void navigator.clipboard?.writeText(url).then(() => avisar(t('agenda.copiado')))}>
            {t('agenda.copiar')}
          </button>
        </div>
      )}
      {!readOnly && (
        <div className="acciones">
          <button type="button" className="boton-secundario" onClick={() => void create()}>
            {url ? t('agenda.icalOtro') : t('agenda.icalCrear')}
          </button>
          <button type="button" className="boton-secundario" onClick={() => void revoke()}>
            {t('agenda.icalRevocar')}
          </button>
        </div>
      )}
    </>
  )
}
