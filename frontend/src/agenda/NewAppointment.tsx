import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { useDeferredValue, useState } from 'react'
import { ComboBox, Input, Label, ListBox, ListBoxItem, Popover } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'

import { ApiError, api } from '../api/client'
import { useMe } from '../app/session'
import { fullName, type Patient } from '../patients/types'
import { Floating } from '../ui/Floating'
import { formatCalendarDay } from '../ui/format'
import { DateInput, Notice, Skeleton, TimeInput } from '../ui/forms'
import '../ui/ui.css'
import './agenda.css'
import { MODALITY, roomNames, useLocations, useOrg, useTherapists, useTypes, type Appointment } from './data'
import { dayIn, repeatRule, type Repeat } from './dates'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface Clash {
  fecha: string
  code: string
}

const ONLINE = 'en_linea' // valor del select de sala: la cita va sin sala

interface Props {
  open: boolean
  onClose: () => void
  /** Día con el que abre (la agenda pasa el que se está viendo). */
  fecha?: string
  /** Paciente ya elegido (desde su ficha). */
  paciente?: number
}

/** Nueva cita en ventana flotante. Al cerrarse se desmonta: cada vez abre limpia. */
export function NewAppointmentDialog({ open, onClose, ...rest }: Props) {
  return (
    <Floating open={open} onClose={onClose} aria-labelledby="nueva-cita-titulo" className="nueva-cita">
      <NewAppointment onClose={onClose} {...rest} />
    </Floating>
  )
}

function NewAppointment({ onClose, fecha, paciente }: Omit<Props, 'open'>) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const me = useMe()
  const org = useOrg()
  const types = useTypes()
  const locations = useLocations()
  const therapists = useTherapists()
  const rooms = roomNames(locations.data)
  const preset = paciente === undefined ? null : String(paciente)

  const presetPatient = useQuery({
    queryKey: ['paciente', preset],
    queryFn: () => api<Patient>(`/api/pacientes/${preset}`),
    enabled: preset !== null,
  })
  // null = aún no escribe: el paciente que viene de su ficha se ve en el campo, como si se hubiera elegido.
  const [typed, setQ] = useState<string | null>(null)
  const q = typed ?? (presetPatient.data ? fullName(presetPatient.data) : '')
  const query = useDeferredValue(q.trim())
  const patients = useQuery({
    queryKey: ['pacientes', query, false],
    queryFn: () => api<Patient[]>(`/api/pacientes?q=${encodeURIComponent(query)}&archivados=false&limite=50`),
    placeholderData: keepPreviousData,
  })

  const [patient, setPatient] = useState(preset ?? '')
  const [therapist, setTherapist] = useState('')
  const [typeId, setTypeId] = useState('')
  const [room, setRoom] = useState('')
  const [date, setDate] = useState(fecha ?? '')
  const [time, setTime] = useState('')
  const [confirmed, setConfirmed] = useState(true)
  const [repeat, setRepeat] = useState<Repeat>('no')
  const [count, setCount] = useState('10')
  const [clashes, setClashes] = useState<Clash[]>([])
  // Tras intentar agendar, cada campo que falta lo dice debajo (y se corrige al llenarlo).
  const [checked, setChecked] = useState(false)

  const active = types.data?.filter((x) => x.activo) ?? []
  const chosenType = active.find((x) => String(x.id) === typeId) ?? active[0]
  const chosenTherapist = therapist || String(therapists.data?.[0]?.id ?? '')
  const both = chosenType?.modalidad === 'ambas'
  const chosenRoom = room || String([...rooms.keys()][0] ?? (both ? ONLINE : ''))
  const showRoom = chosenType?.modalidad !== 'en_linea'
  const inPerson = showRoom && chosenRoom !== ONLINE
  const tz = org.data?.zona_horaria
  // El elegido siempre está en la lista: si no, el campo no sabría qué nombre mostrar.
  const options = [...(presetPatient.data ? [presetPatient.data] : []), ...(patients.data ?? []).filter((p) => String(p.id) !== preset)].slice(0, 8)

  const missing = [
    !patient && 'paciente',
    !date && 'fecha',
    !time && 'hora',
    repeat !== 'no' && !(Number(count) >= 2 && Number(count) <= 52) && 'veces',
  ].filter((x): x is string => Boolean(x))
  const shownMissing = checked ? missing : []
  const invalid = (id: string) =>
    shownMissing.includes(id) ? { 'aria-invalid': true, 'aria-describedby': `${id}-error` } : {}
  const fieldError = (id: string) =>
    shownMissing.includes(id) && (
      <p className="error-campo" id={`${id}-error`}>
        {t(`agenda.falta.${id}`)}
      </p>
    )

  if (types.isPending || therapists.isPending || org.isPending) return <Skeleton />
  if (active.length === 0)
    return (
      <>
        <h2 id="nueva-cita-titulo">{t('agenda.nueva')}</h2>
        <Notice>
          {me.data?.rol === 'admin' ? t('agenda.sinTiposAdmin') : t('agenda.sinTipos')}{' '}
          {me.data?.rol === 'admin' && <Link to="?ajustes=tipos">{t('agenda.tipos')}</Link>}
        </Notice>
      </>
    )

  const submit = async () => {
    setClashes([])
    if (missing.length) {
      setChecked(true)
      avisarError(t('mensajes.faltanCampos'))
      const el = document.getElementById(missing[0])
      // La fecha es un grupo de segmentos: el foco va al primero (el día).
      ;(el?.querySelector<HTMLElement>('[contenteditable]') ?? el)?.focus()
      return
    }
    const rule = repeatRule(repeat, Number(count))
    const body = {
      terapeuta: Number(chosenTherapist),
      paciente: Number(patient),
      tipo: chosenType.id,
      sala: inPerson ? Number(chosenRoom) : null,
      inicio: `${date}T${time}`,
      estado: confirmed ? 'confirmada' : 'solicitada',
      ...(rule ? { repetir: rule } : {}),
    }
    try {
      const out = rule
        ? (await api<{ citas: Appointment[] }>('/api/agenda/series', { method: 'POST', body })).citas[0]
        : await api<Appointment>('/api/agenda/citas', { method: 'POST', body })
      await client.invalidateQueries({ queryKey: ['citas'] })
      await client.invalidateQueries({ queryKey: ['mi-dia'] })
      avisar(t(rule ? 'mensajes.serieCreada' : 'mensajes.citaCreada'))
      onClose()
      navigate(`/agenda?vista=dia&fecha=${tz ? dayIn(out.inicio, tz) : date}&cita=${out.uid}`)
    } catch (e) {
      if (e instanceof ApiError && Array.isArray(e.extra.fechas)) setClashes(e.extra.fechas as Clash[])
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <>
      <h2 id="nueva-cita-titulo">{t('agenda.nueva')}</h2>
      <form
        className="form forma-cita"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <fieldset>
          <legend>{t('agenda.quien')}</legend>
          {/* Un solo campo: se escribe y la lista se filtra al momento; flechas + Enter o clic eligen. */}
          <ComboBox
            className="campo"
            items={options}
            inputValue={q}
            onInputChange={setQ}
            selectedKey={patient || null}
            onSelectionChange={(key) => {
              // Con texto y selección controlados, react-aria deja a la app escribir el nombre elegido.
              const chosen = options.find((p) => String(p.id) === key)
              setPatient(chosen ? String(chosen.id) : '')
              if (chosen) setQ(fullName(chosen))
            }}
            defaultFilter={() => true} // ya filtra el servidor (también por teléfono y correo)
            menuTrigger="focus"
            allowsEmptyCollection
          >
            <Label>{t('agenda.paciente')}</Label>
            <Input id="paciente" placeholder={t('agenda.elegirPaciente')} {...invalid('paciente')} />
            {fieldError('paciente')}
            <Popover className="combo-lista" placement="bottom start">
              <ListBox<Patient> renderEmptyState={() => <p className="combo-vacio">{t('agenda.sinPacientes')}</p>}>
                {(p) => <ListBoxItem id={String(p.id)}>{fullName(p)}</ListBoxItem>}
              </ListBox>
            </Popover>
          </ComboBox>
          {(therapists.data?.length ?? 0) > 1 && (
            <div className="campo">
              <label htmlFor="terapeuta">{t('agenda.terapeuta')}</label>
              <select id="terapeuta" required value={chosenTherapist} onChange={(e) => setTherapist(e.target.value)}>
                {therapists.data?.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.nombre}
                  </option>
                ))}
              </select>
            </div>
          )}
        </fieldset>
        <fieldset>
          <legend>{t('agenda.cuando')}</legend>
          <div className="campo">
            <label htmlFor="tipo">{t('agenda.tipo')}</label>
            <select id="tipo" value={chosenType.id} onChange={(e) => setTypeId(e.target.value)}>
              {active.map((x) => (
                <option key={x.id} value={x.id}>
                  {t('agenda.tipoOpcion', { nombre: x.nombre, modalidad: t(MODALITY[x.modalidad]), minutos: x.duracion })}
                </option>
              ))}
            </select>
          </div>
          <DateInput
            id="fecha"
            label={t('agenda.fecha')}
            isRequired
            value={date}
            onChange={setDate}
            error={shownMissing.includes('fecha') ? t('agenda.falta.fecha') : undefined}
          />
          <TimeInput
            id="hora"
            label={t('agenda.hora')}
            isRequired
            value={time}
            onChange={setTime}
            error={shownMissing.includes('hora') ? t('agenda.falta.hora') : undefined}
          />
          {showRoom && (
            <div className="campo">
              <label htmlFor="sala">{t('agenda.sala')}</label>
              <select id="sala" required value={chosenRoom} onChange={(e) => setRoom(e.target.value)}>
                {[...rooms].map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
                {both && <option value={ONLINE}>{t('agenda.enLinea')}</option>}
              </select>
              {rooms.size === 0 && !both && <p className="error-campo">{t('agenda.sinSalas')}</p>}
            </div>
          )}
          <div className="campo">
            <label htmlFor="repetir">{t('agenda.repetir')}</label>
            <select id="repetir" value={repeat} onChange={(e) => setRepeat(e.target.value as Repeat)}>
              {(['no', 'semanal', 'quincenal', 'mensual'] as const).map((r) => (
                <option key={r} value={r}>
                  {t(`agenda.repeticion.${r}`)}
                </option>
              ))}
            </select>
          </div>
          {repeat !== 'no' && (
            <div className="campo">
              <label htmlFor="veces">{t('agenda.veces')}</label>
              <input id="veces" type="number" min={2} max={52} required {...invalid('veces')} value={count} onChange={(e) => setCount(e.target.value)} />
              {fieldError('veces')}
            </div>
          )}
          <label className="casilla-simple">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            {t('agenda.yaConfirmada')}
          </label>
        </fieldset>
        {clashes.length > 0 && (
          <ul className="errores-plantilla">
            {clashes.map((c) => (
              <li key={c.fecha}>
                {t('agenda.choque', { fecha: formatCalendarDay(c.fecha), motivo: t(`agenda.choques.${c.code}`, { defaultValue: c.code }) })}
              </li>
            ))}
          </ul>
        )}
        <div className="acciones">
          <button type="submit" className="boton">
            {repeat === 'no' ? t('agenda.agendar') : t('agenda.agendarSerie', { veces: count })}
          </button>
          <button type="button" className="enlace" onClick={onClose}>
            {t('app.cancelar')}
          </button>
        </div>
      </form>
    </>
  )
}
