import { useQuery } from '@tanstack/react-query'
import { useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'

import { api } from '../api/client'
import { Floating } from '../ui/Floating'
import { formatCalendarDay, formatTime } from '../ui/format'
import { Notice, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import '../ui/ui.css'
import './agenda.css'
import { AppointmentPanel } from './AppointmentPanel'
import { PlusIcon } from '../app/icons'
import { roomNames, useLocations, useOrg, useTherapists, useTypes, type Appointment } from './data'
import { addDays, dayIn, dayLabel, dayRangeLabel, weekStartOf, minutesIn } from './dates'
import { hourRange, lanes } from './calendar'
import { MonthCalendar } from './MonthCalendar'
import { NewAppointmentDialog } from './NewAppointment'
import { RoomOccupancy } from './RoomOccupancy'
import { BookingBell } from '../today/BookingBell'

type View = 'dia' | 'semana'

export function Agenda() {
  const { t, i18n } = useTranslation()
  const locale = i18n.language === 'en' ? 'en' : 'es-MX'
  const [params, setParams] = useSearchParams()
  const readOnly = useReadOnly()
  const [booking, setBooking] = useState(false)
  const org = useOrg()
  const tz = org.data?.zona_horaria
  const today = tz ? dayIn(new Date(), tz) : null
  const view: View = params.get('vista') === 'semana' ? 'semana' : 'dia'
  const day = params.get('fecha') ?? today
  const therapist = params.get('terapeuta')
  const selected = params.get('cita')
  const from = day && (view === 'semana' ? weekStartOf(day) : day)
  const to = from && addDays(from, view === 'semana' ? 7 : 1)

  const appointments = useQuery({
    queryKey: ['citas', from, to, therapist],
    queryFn: () => api<Appointment[]>(`/api/agenda/citas?desde=${from}&hasta=${to}${therapist ? `&terapeuta=${therapist}` : ''}`),
    enabled: from !== null,
  })
  const occupancy = useQuery({
    queryKey: ['ocupacion', from, to],
    queryFn: () => api<{ sala: number; inicio: string; fin: string }[]>(`/api/agenda/ocupacion?desde=${from}&hasta=${to}`),
    enabled: from !== null,
  })
  const types = useTypes()
  const locations = useLocations()
  const therapists = useTherapists()
  const typeOf = new Map(types.data?.map((x) => [x.id, x]))
  const rooms = roomNames(locations.data)
  const therapistName = new Map(therapists.data?.map((x) => [x.id, x.nombre]))

  if (!tz || !day || !from) return org.isError ? <Notice kind="error">{t('app.error')}</Notice> : <Skeleton />

  const set = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === null) next.delete(k)
      else next.set(k, v)
    }
    setParams(next)
  }
  const step = view === 'semana' ? 7 : 1
  const days = view === 'semana' ? Array.from({ length: 7 }, (_, i) => addDays(from, i)) : [day]
  const byDay = new Map(days.map((d) => [d, (appointments.data ?? []).filter((a) => dayIn(a.inicio, tz) === d)]))
  const current = appointments.data?.find((a) => a.uid === selected)
  const title =
    view === 'semana'
      ? dayRangeLabel(from, addDays(from, 6), locale)
      : formatCalendarDay(day)

  const therapistsShown = (therapists.data?.length ?? 0) > 1 && !therapist

  const item = (a: Appointment, compact: boolean, style?: CSSProperties) => {
    const type = typeOf.get(a.tipo)
    return (
      <li key={a.uid} data-estado={a.estado} aria-current={a.uid === selected ? 'true' : undefined} style={style}>
        <button type="button" className="cita" onClick={() => set({ cita: a.uid })}>
          <span className="cita-hora">
            {/* Inicio y fin, cada uno en su línea; la raya queda para el lector de pantalla. */}
            <span>{formatTime(a.inicio, tz)}</span>
            <span className="sr-only">–</span>
            <span>{formatTime(a.fin, tz)}</span>
          </span>
          <span className="cita-paciente">{a.paciente_nombre}</span>
          {!compact && (
            <span className="cita-detalle">
              <span className="muestra" style={{ background: type?.color }} aria-hidden="true" />
              {[
                // La modalidad real de la cita la da la sala: un tipo «ambas» se decide en cada cita.
                type && t('agenda.tipoOpcion', { nombre: type.nombre, modalidad: t(a.sala ? 'agenda.presencial' : 'agenda.enLinea'), minutos: type.duracion }),
                a.sala ? rooms.get(a.sala) : null,
                therapistsShown ? therapistName.get(a.terapeuta) : null]
                .filter(Boolean)
                .join(' · ')}
            </span>
          )}
          {a.estado !== 'confirmada' && <span className="etiqueta-estado" data-tono={a.estado === 'cancelada' || a.estado === 'no_asistio' ? 'alerta' : undefined}>{t(`agenda.estados.${a.estado}`)}</span>}
        </button>
      </li>
    )
  }

  // Semana como rejilla de horario: minutos desde medianoche en la zona de la clínica.
  const minutes = (iso: string) => minutesIn(iso, tz)
  const spans = new Map(
    (appointments.data ?? []).map((a) => {
      const inicio = minutes(a.inicio)
      const fin = minutes(a.fin)
      return [a.uid, { inicio, fin: fin <= inicio ? 24 * 60 : fin }] // la que acaba a medianoche
    }),
  )
  const [firstHour, lastHour] = hourRange([...spans.values()], [8, 20])
  const placed = (list: Appointment[]) => {
    const lane = lanes(list.map((a) => spans.get(a.uid)!))
    return list.map((a, i) => {
      const { inicio, fin } = spans.get(a.uid)!
      const style = { '--inicio': inicio - firstHour * 60, '--duracion': fin - inicio, '--carril': lane[i].carril, '--carriles': lane[i].carriles }
      return item(a, true, style as CSSProperties)
    })
  }

  // El día sin citas también es un plano: no queda texto suelto. No se elige, así que no es botón.
  const free = (text: string, wholeDay: boolean) => (
    <ul className="citas">
      <li>
        <p className="cita cita-libre" data-dia={wholeDay || undefined}>
          {text}
        </p>
      </li>
    </ul>
  )

  return (
    <div className="con-contexto" data-vista={view}>
      <section className="trabajo agenda-trabajo" aria-labelledby="titulo">
        <div className="encabezado">
          <h1 id="titulo">{t('agenda.titulo')}</h1>
          <p className="fecha-dia" aria-live="polite">
            {title}
          </p>
          <div className="acciones">
            {/* Las reservaciones por confirmar llegan a la campana, como en Inicio; sin agenda.ver se esconde sola. */}
            <BookingBell />
            {!readOnly && (
              <>
                <button type="button" className="boton" onClick={() => setBooking(true)}>
                  <PlusIcon />
                  {t('agenda.nueva')}
                </button>
                <NewAppointmentDialog open={booking} onClose={() => setBooking(false)} fecha={day} />
              </>
            )}
          </div>
        </div>
        <div className="barra-agenda">
          <div className="grupo" role="group" aria-label={t('agenda.navegar')}>
            <button type="button" className="boton-secundario" onClick={() => set({ fecha: addDays(day, -step), cita: null })}>
              <span className="etiquetas-fijas">
                <span data-activa={view === 'dia' || undefined}>{t('agenda.diaAnterior')}</span>
                <span data-activa={view === 'semana' || undefined}>{t('agenda.semanaAnterior')}</span>
              </span>
            </button>
            <button type="button" className="boton-secundario" onClick={() => set({ fecha: today, cita: null })} aria-current={days.includes(today!) ? 'date' : undefined}>
              {t('agenda.hoy')}
            </button>
            <button type="button" className="boton-secundario" onClick={() => set({ fecha: addDays(day, step), cita: null })}>
              <span className="etiquetas-fijas">
                <span data-activa={view === 'dia' || undefined}>{t('agenda.diaSiguiente')}</span>
                <span data-activa={view === 'semana' || undefined}>{t('agenda.semanaSiguiente')}</span>
              </span>
            </button>
          </div>
          <div className="grupo" role="group" aria-label={t('agenda.vista')}>
            {(['dia', 'semana'] as const).map((v) => (
              <button key={v} type="button" className="boton-secundario" aria-pressed={view === v} onClick={() => set({ vista: v })}>
                {t(`agenda.vistas.${v}`)}
              </button>
            ))}
          </div>
          {(therapists.data?.length ?? 0) > 1 && (
            <div className="campo">
              <label htmlFor="terapeuta">{t('agenda.terapeuta')}</label>
              <select id="terapeuta" value={therapist ?? ''} onChange={(e) => set({ terapeuta: e.target.value || null, cita: null })}>
                <option value="">{t('agenda.todos')}</option>
                {therapists.data?.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.nombre}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
        {appointments.isError && <Notice kind="error">{t('app.error')}</Notice>}
        {appointments.isPending ? (
          <Skeleton />
        ) : view === 'dia' ? (
          (byDay.get(day)?.length ?? 0) === 0 ? (
            appointments.data && free(t('agenda.sinCitasDia'), true)
          ) : (
            <ul className="citas">{byDay.get(day)!.map((a) => item(a, false))}</ul>
          )
        ) : (
          <div className="semana" style={{ '--horas': lastHour - firstHour } as CSSProperties}>
            <ol className="semana-horas" aria-hidden="true">
              {Array.from({ length: lastHour - firstHour }, (_, i) => (
                <li key={i}>{`${String(firstHour + i).padStart(2, '0')}:00`}</li>
              ))}
            </ol>
            {days.map((d) => (
              <section key={d} aria-labelledby={`dia-${d}`} data-hoy={d === today || undefined}>
                <h2 id={`dia-${d}`}>
                  <button type="button" className="enlace" onClick={() => set({ vista: 'dia', fecha: d })}>
                    {dayLabel(d, locale, { weekday: 'short', day: 'numeric' })}
                  </button>
                </h2>
                {byDay.get(d)!.length === 0 ? free(t('agenda.libre'), false) : <ul className="citas">{placed(byDay.get(d)!)}</ul>}
              </section>
            ))}
          </div>
        )}
      </section>
      <aside className="contexto" aria-labelledby="salas-titulo">
        <div className="contexto-fijo">
          {/* key por mes: si la agenda cruza de mes con las flechas, el calendario la sigue. */}
          <MonthCalendar key={from.slice(0, 7)} tz={tz} range={[from, to!]} onPick={(d) => d && set({ fecha: d, cita: null })} />
          <RoomOccupancy rooms={rooms} occupancy={occupancy.data ?? []} days={days} tz={tz} />
        </div>
      </aside>
      {/* La cita flota sobre la agenda: el calendario y las salas siguen a la vista. ?cita= manda. */}
      <Floating open={current !== undefined} onClose={() => set({ cita: null })} aria-labelledby="contexto-titulo">
        {current && (
          <AppointmentPanel
            key={current.uid}
            appointment={current}
            type={typeOf.get(current.tipo)}
            therapist={therapistName.get(current.terapeuta)}
            locations={locations.data ?? []}
            timeZone={tz}
          />
        )}
      </Floating>
    </div>
  )
}
