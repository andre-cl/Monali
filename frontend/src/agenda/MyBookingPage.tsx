import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router'

import { ApiError, api } from '../api/client'
import { Standalone } from '../app/pages/Standalone'
import { Field, Notice } from '../ui/forms'
import '../ui/ui.css'
import './agenda.css'
import { whenIn } from './dates'
import { useEmbed } from './embed'
import { SlotPicker } from './SlotPicker'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface Booking {
  folio: string
  estado: 'pendiente' | 'aprobada' | 'rechazada' | 'cancelada' | 'completada' | 'no_asistio'
  tipo: string
  tipo_id: number
  terapeuta: string
  terapeuta_id: number
  inicio: string
  fin: string
  confirmada: boolean
  se_puede_cambiar: boolean
  cancelacion_horas: number
}

/** /r/<dirección>/cita: con folio y código el paciente ve su cita y la confirma, cancela o mueve
 * sin cuenta (fase 10b). Con la zona de la clínica, que da la página pública. */
export function MyBookingPage() {
  const { t } = useTranslation()
  const { slug = '' } = useParams()
  const search = useEmbed(t('miCita.titulo'))
  const base = `/api/public/v1/${encodeURIComponent(slug)}`
  const [folio, setFolio] = useState('')
  const [code, setCode] = useState('')
  const [tz, setTz] = useState('')
  const [last, setLast] = useState('')
  const [booking, setBooking] = useState<Booking | null>(null)
  const [moving, setMoving] = useState(false)
  const [asking, setAsking] = useState(false) // cancelar pide un segundo clic
  const [slot, setSlot] = useState('')

  const call = async (action: string, extra: object = {}, message = '') => {
    try {
      if (!tz) {
        const page = await api<{ zona_horaria: string; reservas_hasta: string }>(base)
        setTz(page.zona_horaria)
        setLast(page.reservas_hasta)
      }
      const path = `${base}/citas/${encodeURIComponent(folio.trim())}${action ? `/${action}` : ''}`
      setBooking(await api<Booking>(path, { method: 'POST', body: { codigo: code.trim(), ...extra } }))
      setMoving(false)
      setAsking(false)
      setSlot('')
      if (message) avisar(message)
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 429 ? t('remota.muchosIntentos') : mensajeError(e, t))
    }
  }

  const active = booking && (booking.estado === 'pendiente' || booking.estado === 'aprobada')

  return (
    <Standalone>
      <h1>{t('miCita.titulo')}</h1>
      {!booking ? (
        <Form
          className="form"
          onSubmit={(e) => {
            e.preventDefault()
            void call('')
          }}
        >
          <p className="detalle">{t('miCita.texto')}</p>
          <Field label={t('reservas.folio')} value={folio} onChange={setFolio} isRequired autoComplete="off" />
          <Field label={t('reservas.codigo')} value={code} onChange={setCode} isRequired inputMode="numeric" autoComplete="one-time-code" />
          <Button type="submit" className="boton">
            {t('miCita.ver')}
          </Button>
        </Form>
      ) : (
        <>
          <dl className="reserva-folio">
            <dt>{t('reservas.folio')}</dt>
            <dd>{booking.folio}</dd>
            <dt>{t('miCita.estado')}</dt>
            <dd>{t(`miCita.estados.${booking.estado}`)}</dd>
            <dt>{t('miCita.cuando')}</dt>
            <dd>{whenIn(booking.inicio, tz)}</dd>
            <dt>{t('miCita.con')}</dt>
            <dd>
              {booking.terapeuta} · {booking.tipo}
            </dd>
          </dl>
          {booking.confirmada && <Notice>{t('miCita.confirmada')}</Notice>}
          {active && !booking.se_puede_cambiar && <p className="detalle">{t('miCita.tarde', { count: booking.cancelacion_horas })}</p>}
          {active && (
            <div className="acciones">
              {booking.estado === 'aprobada' && !booking.confirmada && (
                <Button className="boton" onPress={() => void call('confirmar', {}, t('miCita.listo'))}>
                  {t('miCita.confirmar')}
                </Button>
              )}
              {booking.se_puede_cambiar && (
                <>
                  <Button className="boton-secundario" onPress={() => setMoving(!moving)}>
                    {t('miCita.reprogramar')}
                  </Button>
                  {asking ? (
                    <Button className="boton-peligro" onPress={() => void call('cancelar', {}, t('miCita.cancelada'))}>
                      {t('miCita.siCancelar')}
                    </Button>
                  ) : (
                    <Button className="boton-secundario" onPress={() => setAsking(true)}>
                      {t('miCita.cancelar')}
                    </Button>
                  )}
                </>
              )}
            </div>
          )}
          {moving && (
            <>
              <SlotPicker base={base} tz={tz} last={last} type={booking.tipo_id} therapist={booking.terapeuta_id} slot={slot} onSlot={setSlot} />
              {slot && (
                <Button className="boton" onPress={() => void call('reprogramar', { inicio: slot }, t('miCita.movida', { cuando: whenIn(slot, tz) }))}>
                  {t('miCita.moverA', { cuando: whenIn(slot, tz) })}
                </Button>
              )}
            </>
          )}
        </>
      )}
      <p className="detalle">
        <Link to={{ pathname: `/r/${encodeURIComponent(slug)}`, search }}>{t('miCita.pedirOtra')}</Link>
      </p>
    </Standalone>
  )
}
