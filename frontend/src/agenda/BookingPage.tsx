import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router'

import { ApiError, api } from '../api/client'
import { Standalone } from '../app/pages/Standalone'
import { Status } from '../app/pages/Status'
import { Field, Notice } from '../ui/forms'
import '../ui/ui.css'
import './agenda.css'
import { type Challenge, solveAltcha } from './altcha'
import { MODALITY, type AppointmentType } from './data'
import { whenIn } from './dates'
import { useEmbed } from './embed'
import { SlotPicker } from './SlotPicker'
import { avisarError, mensajeError } from '../ui/avisos'

interface Page {
  nombre: string
  zona_horaria: string
  cancelacion_horas: number
  altcha: boolean
  reservas_hasta: string
  tipos: (Pick<AppointmentType, 'id' | 'nombre' | 'duracion' | 'modalidad' | 'precio' | 'moneda'>)[]
  terapeutas: { id: number; nombre: string }[]
}

const BLANK = { nombres: '', apellidos: '', email: '', telefono: '' }

/** /r/<dirección>: el paciente pide una cita sin cuenta (fase 10a). Queda pendiente
 * hasta que la agenda la aprueba; mientras, su hueco ya no se ofrece a nadie más. Al pedirla
 * recibe folio y código para verla, confirmarla, cancelarla o moverla (fase 10b). */
export function BookingPage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { slug = '' } = useParams()
  const search = useEmbed(t('reservas.titulo'))
  const base = `/api/public/v1/${encodeURIComponent(slug)}`
  const page = useQuery({ queryKey: ['reservas', slug], queryFn: () => api<Page>(base), retry: false, staleTime: Infinity })
  const [typeId, setTypeId] = useState<number | null>(null)
  const [therapistId, setTherapistId] = useState<number | null>(null)
  const [slot, setSlot] = useState('')
  const [step, setStep] = useState<'horario' | 'datos' | 'resumen'>('horario')
  const [contact, setContact] = useState(BLANK)
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState<{ cuando: string; folio: string; codigo: string } | null>(null)

  const info = page.data
  const tz = info?.zona_horaria
  const type = info?.tipos.find((x) => x.id === typeId) ?? info?.tipos[0]
  const therapist = therapistId ?? info?.terapeutas[0]?.id

  if (page.isPending) return <Status kind="cargando" />
  if (!info || !tz || !type || !therapist) {
    return (
      <Standalone>
        <h1>{t('reservas.titulo')}</h1>
        <Notice kind="error">{info ? t('reservas.sinHorarios') : t('reservas.noDisponible')}</Notice>
      </Standalone>
    )
  }
  if (sent) {
    return (
      <Standalone>
        <h1>{info.nombre}</h1>
        <Notice>{t('reservas.recibida', { cuando: sent.cuando })}</Notice>
        <p>{t('reservas.guarda')}</p>
        <dl className="reserva-folio">
          <dt>{t('reservas.folio')}</dt>
          <dd>{sent.folio}</dd>
          <dt>{t('reservas.codigo')}</dt>
          <dd>{sent.codigo}</dd>
        </dl>
        <Link to={{ pathname: `/r/${encodeURIComponent(slug)}/cita`, search }}>{t('reservas.verCita')}</Link>
      </Standalone>
    )
  }

  const choose = (change: () => void) => {
    change()
    setSlot('')
  }

  const send = async () => {
    setBusy(true)
    try {
      let altcha = ''
      if (info.altcha) altcha = (await solveAltcha(await api<Challenge>(`${base}/reto`))) ?? ''
      const answer = await api<{ folio: string; codigo: string }>(`${base}/solicitudes`, {
        method: 'POST',
        body: { terapeuta: therapist, tipo: type.id, inicio: slot, altcha, ...contact },
      })
      setSent({ cuando: whenIn(slot, tz), ...answer })
    } catch (e) {
      if (e instanceof ApiError && e.code === 'hueco') {
        setSlot('')
        setStep('horario')
        await queryClient.invalidateQueries({ queryKey: ['reservas-huecos'] })
      }
      avisarError(e instanceof ApiError && e.status === 429 ? t('remota.muchosIntentos') : mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }
  const set = (field: keyof typeof BLANK) => (value: string) => setContact({ ...contact, [field]: value })
  const n = step === 'horario' ? 1 : step === 'datos' ? 2 : 3

  return (
    <Standalone>
      <h1>{info.nombre}</h1>
      <p className="detalle">{t('reservas.texto')}</p>
      {step === 'horario' && (
        <p className="detalle">
          <Link to={{ pathname: `/r/${encodeURIComponent(slug)}/cita`, search }}>{t('reservas.yaTengo')}</Link>
        </p>
      )}
      <p className="detalle">{t('reservas.paso', { n })}</p>
      <Form
        className="form reserva"
        onSubmit={(e) => {
          e.preventDefault()
          if (step === 'datos') setStep('resumen')
          else void send()
        }}
      >
        {step === 'horario' && (
          <>
            {info.tipos.length > 1 && (
              <div className="campo">
                <label htmlFor="reserva-tipo">{t('agenda.tipo')}</label>
                <select id="reserva-tipo" value={type.id} onChange={(e) => choose(() => setTypeId(Number(e.target.value)))}>
                  {info.tipos.map((x) => (
                    <option key={x.id} value={x.id}>
                      {t('agenda.tipoOpcion', { nombre: x.nombre, modalidad: t(MODALITY[x.modalidad]), minutos: x.duracion })}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {info.terapeutas.length > 1 && (
              <div className="campo">
                <label htmlFor="reserva-terapeuta">{t('agenda.terapeuta')}</label>
                <select id="reserva-terapeuta" value={therapist} onChange={(e) => choose(() => setTherapistId(Number(e.target.value)))}>
                  {info.terapeutas.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.nombre}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <SlotPicker
              key={`${type.id}-${therapist}`}
              base={base}
              tz={tz}
              last={info.reservas_hasta}
              type={type.id}
              therapist={therapist}
              slot={slot}
              onSlot={(s) => {
                setSlot(s)
                if (s) setStep('datos')
              }}
            />
          </>
        )}
        {step === 'datos' && (
          <fieldset>
            <legend>{t('reservas.tusDatos', { cuando: whenIn(slot, tz) })}</legend>
            <Field label={t('pacientes.campos.nombres')} value={contact.nombres} onChange={set('nombres')} isRequired autoComplete="given-name" />
            <Field label={t('pacientes.campos.apellidos')} value={contact.apellidos} onChange={set('apellidos')} isRequired autoComplete="family-name" />
            <Field label={t('pacientes.campos.email')} type="email" value={contact.email} onChange={set('email')} isRequired autoComplete="email" />
            <Field label={t('pacientes.campos.telefono')} type="tel" value={contact.telefono} onChange={set('telefono')} isRequired autoComplete="tel" />
            <p className="detalle">{t('reservas.privacidad')}</p>
          </fieldset>
        )}
        {step === 'resumen' && (
          <section aria-labelledby="reserva-resumen">
            <h2 id="reserva-resumen">{t('reservas.resumen')}</h2>
            <dl className="reserva-folio">
              <dt>{t('agenda.tipo')}</dt>
              <dd>{t('agenda.tipoOpcion', { nombre: type.nombre, modalidad: t(MODALITY[type.modalidad]), minutos: type.duracion })}</dd>
              {info.terapeutas.length > 1 && (
                <>
                  <dt>{t('agenda.terapeuta')}</dt>
                  <dd>{info.terapeutas.find((x) => x.id === therapist)?.nombre}</dd>
                </>
              )}
              <dt>{t('agenda.cuando')}</dt>
              <dd>{whenIn(slot, tz)}</dd>
              <dt>{t('reservas.nombre')}</dt>
              <dd>{`${contact.nombres} ${contact.apellidos}`}</dd>
              <dt>{t('pacientes.campos.email')}</dt>
              <dd>{contact.email}</dd>
              <dt>{t('pacientes.campos.telefono')}</dt>
              <dd>{contact.telefono}</dd>
            </dl>
            <p className="detalle">{info.cancelacion_horas ? t('reservas.politica', { count: info.cancelacion_horas }) : t('reservas.politicaLibre')}</p>
          </section>
        )}
        {step !== 'horario' && (
          <div className="acciones">
            <Button className="boton-secundario" onPress={() => setStep(step === 'resumen' ? 'datos' : 'horario')}>
              {t('reservas.atras')}
            </Button>
            <Button type="submit" className="boton" isDisabled={busy}>
              {step === 'datos' ? t('reservas.continuar') : busy && info.altcha ? t('reservas.verificando') : t('reservas.confirmar')}
            </Button>
          </div>
        )}
      </Form>
    </Standalone>
  )
}
