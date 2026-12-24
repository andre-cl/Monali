import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router'

import { ApiError, api } from '../../api/client'
import { Standalone } from '../../app/pages/Standalone'
import { Status } from '../../app/pages/Status'
import { ready } from '../../crypto/envelope'
import { b64d } from '../../crypto/keys'
import { useLabel, type Text } from '../../notes/label'
import { Field, Notice } from '../../ui/forms'
import { fillConsent, sealRemoteConsent } from '../client'
import { Markdown } from './Markdown'
import { SignaturePad } from './SignaturePad'
import './record.css'
import { avisarError, mensajeError } from '../../ui/avisos'

interface Page {
  expediente: string
  nombre: Text
  texto: Text
  profesionista: string
  cedula: string
  llave_publica: string
  key_id: string
}

/** /c/<token>: el paciente firma su consentimiento sin sesión (fase 9c). Escribe su
 * nombre, que llena {{paciente}} (el del expediente va cifrado y aquí no hay llave), y lo que vio
 * se sella aquí a la pública del link. Al servidor solo le llega el SHA-256 del texto. */
export function RemoteConsentPage() {
  const { t } = useTranslation()
  const label = useLabel()
  const { token = '' } = useParams()
  const page = useQuery({
    queryKey: ['consentimiento-remoto', token],
    queryFn: () => api<Page>(`/api/c/${encodeURIComponent(token)}`),
    retry: false,
    staleTime: Infinity,
  })
  const [name, setName] = useState('')
  const [trazo, setTrazo] = useState<string | null>(null)
  const [state, setState] = useState<'firmando' | 'enviado' | 'no_disponible'>('firmando')

  if (page.isPending) return <Status kind="cargando" />
  const info = page.data
  if (!info || state === 'no_disponible') {
    return (
      <Standalone>
        <h1>{t('remota.consentimiento')}</h1>
        <Notice kind="error">{t('remota.consentimientoNoDisponible')}</Notice>
      </Standalone>
    )
  }
  if (state === 'enviado') {
    return (
      <Standalone>
        <h1>{t('remota.consentimiento')}</h1>
        <Notice>{t('remota.consentimientoGracias')}</Notice>
      </Standalone>
    )
  }

  const nombre = name.trim()
  const texto = fillConsent(label(info.texto), { paciente: nombre, profesionista: info.profesionista, cedula: info.cedula })

  const send = async () => {
    await ready
    const body = sealRemoteConsent(b64d(info.llave_publica), info.key_id, info.expediente, crypto.randomUUID(), { texto, nombre, trazo })
    try {
      await api(`/api/c/${encodeURIComponent(token)}`, { method: 'POST', body })
      setState('enviado')
    } catch (e) {
      if (e instanceof ApiError && e.code === 'link_no_disponible') return setState('no_disponible')
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError && e.status === 429 ? t('remota.muchosIntentos') : t('app.error'))
    }
  }

  return (
    <Standalone>
      <h1>{label(info.nombre)}</h1>
      <p className="detalle">{t('remota.consentimientoPrivacidad')}</p>
      <Form className="form" onSubmit={(e) => (e.preventDefault(), void send())}>
        <Field label={t('expediente.consentimientos.nombre')} value={name} onChange={setName} isRequired />
        <div className="consentimiento" aria-live="polite">
          <Markdown source={texto} />
        </div>
        <SignaturePad onChange={setTrazo} />
        <Button type="submit" className="boton" isDisabled={!nombre}>
          {t('expediente.consentimientos.aceptar')}
        </Button>
      </Form>
    </Standalone>
  )
}
