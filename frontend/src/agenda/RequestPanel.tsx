import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { fullName, type Patient } from '../patients/types'
import { formatCalendarDay, formatTime } from '../ui/format'
import { roomNames, type AppointmentType, type BookingRequest, type Location } from './data'
import { dayIn } from './dates'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface Props {
  request: BookingRequest
  type: AppointmentType | undefined
  therapist: string | undefined
  locations: Location[]
  timeZone: string
  onDone: () => void
}

const NEW = 'nuevo' // valor del select de paciente: darlo de alta con los datos de la solicitud
const ONLINE = 'en_linea' // valor del select de sala: la cita va sin sala

/** Atender una solicitud de la página pública (fase 10a): elegir o dar de alta al paciente,
 * la sala si es presencial, y aprobar (queda confirmada) o rechazar. */
export function RequestPanel({ request: r, type, therapist, locations, timeZone, onDone }: Props) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const c = r.contacto
  // Quien pide puede ya ser paciente: se buscan por correo y por apellidos (el servidor ignora acentos).
  const matches = useQuery({
    queryKey: ['pacientes-parecidos', r.uid],
    queryFn: async () => {
      const found = await Promise.all(
        [c.email, c.apellidos].map((q) => api<Patient[]>(`/api/pacientes?q=${encodeURIComponent(q)}&archivados=false&limite=8`)),
      )
      return [...new Map(found.flat().map((p) => [p.id, p])).values()].slice(0, 8)
    },
  })
  const rooms = roomNames(locations)
  const [patient, setPatient] = useState(NEW)
  const [room, setRoom] = useState('')
  const showRoom = type?.modalidad !== 'en_linea'
  const chosenRoom = room || String([...rooms.keys()][0] ?? (type?.modalidad === 'ambas' ? ONLINE : ''))

  const refresh = () =>
    Promise.all(['solicitudes', 'citas', 'ocupacion', 'mi-dia'].map((key) => client.invalidateQueries({ queryKey: [key] })))
  const failed = (e: unknown) => avisarError(mensajeError(e, t))

  const approve = async () => {
    try {
      let paciente = Number(patient)
      if (patient === NEW) {
        paciente = (await api<Patient>('/api/pacientes', { method: 'POST', body: c })).id
        setPatient(String(paciente)) // si la cita choca, reintentar no lo da de alta otra vez
        await matches.refetch()
      }
      const sala = showRoom && chosenRoom !== ONLINE ? Number(chosenRoom) : null
      await api(`/api/agenda/solicitudes/${r.uid}/aprobar`, { method: 'POST', body: { paciente, sala } })
      await refresh()
      avisar(t('mensajes.solicitudAprobada'))
      onDone()
    } catch (e) {
      failed(e)
    }
  }
  const reject = async () => {
    try {
      await api(`/api/agenda/solicitudes/${r.uid}/rechazar`, { method: 'POST' })
      await refresh()
      avisar(t('mensajes.solicitudRechazada'))
      onDone()
    } catch (e) {
      failed(e)
    }
  }

  return (
    <div className="panel-cita">
      <h2 id="solicitud-titulo">{t('agenda.solicitudes.de', { nombre: fullName(c) })}</h2>
      <dl className="ficha">
        {r.folio && (
          <>
            <dt>{t('reservas.folio')}</dt>
            <dd>{r.folio}</dd>
          </>
        )}
        <dt>{t('agenda.cuando')}</dt>
        <dd>
          {formatCalendarDay(dayIn(r.inicio, timeZone))} · {formatTime(r.inicio, timeZone)}–{formatTime(r.fin, timeZone)}
        </dd>
        <dt>{t('agenda.tipo')}</dt>
        <dd>{type?.nombre ?? '—'}</dd>
        {therapist && (
          <>
            <dt>{t('agenda.terapeuta')}</dt>
            <dd>{therapist}</dd>
          </>
        )}
        <dt>{t('pacientes.campos.email')}</dt>
        <dd>
          <a href={`mailto:${c.email}`}>{c.email}</a>
        </dd>
        <dt>{t('pacientes.campos.telefono')}</dt>
        <dd>
          <a href={`tel:${c.telefono}`}>{c.telefono}</a>
        </dd>
      </dl>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          void approve()
        }}
      >
        <div className="campo">
          <label htmlFor="solicitud-paciente">{t('agenda.paciente')}</label>
          <select id="solicitud-paciente" value={patient} onChange={(e) => setPatient(e.target.value)}>
            {patient === NEW && (
              <option value={NEW}>{t('agenda.solicitudes.nuevo', { nombre: fullName(c) })}</option>
            )}
            {matches.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {fullName(p)}
                {p.email ? ` · ${p.email}` : ''}
              </option>
            ))}
          </select>
        </div>
        {showRoom && (
          <div className="campo">
            <label htmlFor="solicitud-sala">{t('agenda.sala')}</label>
            <select id="solicitud-sala" required value={chosenRoom} onChange={(e) => setRoom(e.target.value)}>
              {[...rooms].map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
              {type?.modalidad === 'ambas' && <option value={ONLINE}>{t('agenda.enLinea')}</option>}
            </select>
          </div>
        )}
        <div className="acciones">
          <button type="submit" className="boton">
            {t('agenda.solicitudes.aprobar')}
          </button>
          <button type="button" className="boton-secundario" onClick={() => void reject()}>
            {t('agenda.solicitudes.rechazar')}
          </button>
        </div>
      </form>
    </div>
  )
}
