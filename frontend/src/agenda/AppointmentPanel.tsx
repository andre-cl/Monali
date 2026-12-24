import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { formatCalendarDay, formatTime } from '../ui/format'
import { DateInput, TimeInput } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import { NEXT, roomNames, saveAppointment, type Appointment, type AppointmentType, type Location } from './data'
import { dayIn, timeIn } from './dates'
import { FormPago, PagosCita } from './Pagos'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface Props {
  appointment: Appointment
  type: AppointmentType | undefined
  therapist: string | undefined
  locations: Location[]
  timeZone: string
  /** Abrir ya en «mover» o en la confirmación de cancelar (el ⋯ de Mi día). */
  start?: 'mover' | 'cancelar'
}

/** Lo que se hace con una cita: cambiar su estado, moverla o cancelarla (también lo que falta de su serie). */
// Valor del select de sala para «sin sala». No vacío: un primer <option value=""> invalida un select requerido.
const ONLINE = 'en_linea'

export function AppointmentPanel({ appointment: a, type, therapist, locations, timeZone, start }: Props) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const readOnly = useReadOnly()
  const [moving, setMoving] = useState(start === 'mover')
  const [date, setDate] = useState(dayIn(a.inicio, timeZone))
  const [time, setTime] = useState(timeIn(a.inicio, timeZone))
  const [room, setRoom] = useState(a.sala ? String(a.sala) : ONLINE)
  const [confirm, setConfirm] = useState<'cita' | 'serie' | null>(start === 'cancelar' ? 'cita' : null)
  // La vista de cobro reemplaza todo el panel: solo nombre, saldo y formulario.
  const [cobrando, setCobrando] = useState(false)
  const rooms = roomNames(locations)
  // Cancelada o completada ya no se mueve ni se cancela (el backend también lo impide).
  const open = a.estado !== 'cancelada' && a.estado !== 'completada' && !readOnly

  const run = async (path: string, body: unknown, done: string) => {
    try {
      await saveAppointment(client, path, body)
      avisar(done)
      setMoving(false)
      setConfirm(null)
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }
  const patch = (body: Record<string, unknown>, done: string) => run(`/api/agenda/citas/${a.uid}`, body, done)

  const titulo = (
    <h2 id="contexto-titulo">
      <Link to={`/pacientes/${a.paciente}`}>{a.paciente_nombre}</Link>
    </h2>
  )
  if (cobrando) {
    return (
      <div className="panel-cita">
        {titulo}
        <FormPago cita={a.uid} onDone={() => setCobrando(false)} />
      </div>
    )
  }

  return (
    <div className="panel-cita">
      {titulo}
      <dl className="ficha">
        <dt>{t('agenda.cuando')}</dt>
        <dd>
          {formatCalendarDay(dayIn(a.inicio, timeZone))} ·{' '}
          {formatTime(a.inicio, timeZone)}–{formatTime(a.fin, timeZone)}
        </dd>
        <dt>{t('agenda.tipo')}</dt>
        <dd>{type?.nombre ?? '—'}</dd>
        <dt>{t('agenda.sala')}</dt>
        <dd>{a.sala ? rooms.get(a.sala) : t('agenda.enLinea')}</dd>
        {therapist && (
          <>
            <dt>{t('agenda.terapeuta')}</dt>
            <dd>{therapist}</dd>
          </>
        )}
        <dt>{t('agenda.estado')}</dt>
        <dd>
          {t(`agenda.estados.${a.estado}`)}
          {a.confirmo_asistencia && ` · ${t('agenda.confirmoAsistencia')}`}
        </dd>
      </dl>
      {a.liga && (
        <p>
          <a href={a.liga} target="_blank" rel="noreferrer">
            {t('agenda.liga')}
          </a>
        </p>
      )}
      {open && (
        <div className="acciones">
          {NEXT[a.estado]?.map((s) => (
            <button key={s} type="button" className={s === 'confirmada' ? 'boton' : 'boton-secundario'} onClick={() => void patch({ estado: s }, t(`agenda.hecho.${s}`))}>
              {t(`agenda.marcar.${s}`)}
            </button>
          ))}
          {!moving && (
            <button type="button" className="boton-secundario" onClick={() => setMoving(true)}>
              {t('agenda.mover')}
            </button>
          )}
        </div>
      )}
      {open && moving && (
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault()
            void patch({ inicio: `${date}T${time}`, sala: room === ONLINE ? null : Number(room) }, t('agenda.movida'))
          }}
        >
          <div className="fecha-hora">
            <DateInput label={t('agenda.fecha')} value={date} onChange={setDate} isRequired />
            <TimeInput label={t('agenda.hora')} value={time} onChange={setTime} isRequired />
          </div>
          {type?.modalidad !== 'en_linea' && (
            <div className="campo">
              <label htmlFor="mover-sala">{t('agenda.sala')}</label>
              <select id="mover-sala" required value={room} onChange={(e) => setRoom(e.target.value)}>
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
              {t('agenda.guardarCambio')}
            </button>
            <button type="button" className="boton-secundario" onClick={() => setMoving(false)}>
              {t('app.cancelar')}
            </button>
          </div>
        </form>
      )}
      {open && (
        <div className="zona-peligro">
          {confirm ? (
            <>
              <p role="alert">{confirm === 'serie' ? t('agenda.cancelarSerieConfirmar') : t('agenda.cancelarConfirmar')}</p>
              <div className="acciones">
                <button
                  type="button"
                  className="boton-peligro"
                  onClick={() =>
                    void (confirm === 'serie'
                      ? run(`/api/agenda/series/${a.serie}`, { estado: 'cancelada' }, t('agenda.serieCancelada'))
                      : patch({ estado: 'cancelada' }, t('agenda.hecho.cancelada')))
                  }
                >
                  {t('agenda.siCancelar')}
                </button>
                <button type="button" className="boton-secundario" onClick={() => setConfirm(null)}>
                  {t('agenda.noCancelar')}
                </button>
              </div>
            </>
          ) : (
            <div className="acciones">
              {/* El rojo es para la confirmación: pedir cancelar todavía no cancela nada. */}
              <button type="button" className="boton-secundario" onClick={() => setConfirm('cita')}>
                {t('agenda.cancelarCita')}
              </button>
              {a.serie && (
                <button type="button" className="boton-secundario" onClick={() => setConfirm('serie')}>
                  {t('agenda.cancelarSerie')}
                </button>
              )}
            </div>
          )}
        </div>
      )}
      {/* Fase 15b: lo de la cita (estado, mover, cancelar) antes que el dinero. */}
      <PagosCita cita={a.uid} cancelada={a.estado === 'cancelada'} onRegistrar={() => setCobrando(true)} />
    </div>
  )
}
