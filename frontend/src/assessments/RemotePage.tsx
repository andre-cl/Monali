import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router'

import { ApiError, api } from '../api/client'
import { Standalone } from '../app/pages/Standalone'
import { Status } from '../app/pages/Status'
import { ready } from '../crypto/envelope'
import { b64d } from '../crypto/keys'
import { sealRemoteResult, type ResultContent } from '../records/client'
import { Notice } from '../ui/forms'
import { ApplyForm } from './ApplyForm'
import type { AssessmentDefinition } from './score'
import './assessments.css'

interface Page {
  expediente: string
  definicion: AssessmentDefinition
  llave_publica: string
  key_id: string
}

/** /p/<token>: el paciente contesta sin sesión. Sus respuestas se sellan aquí a la pública del
 * link; el servidor guarda el sobre y si hay alerta, y gasta el link. */
export function RemotePage() {
  const { t } = useTranslation()
  const { token = '' } = useParams()
  const page = useQuery({
    queryKey: ['prueba-remota', token],
    queryFn: () => api<Page>(`/api/p/${encodeURIComponent(token)}`),
    retry: false,
    staleTime: Infinity,
  })
  const [done, setDone] = useState(false)
  const [gone, setGone] = useState(false)

  if (page.isPending) return <Status kind="cargando" />
  const info = page.data
  if (!info || gone) {
    return (
      <Standalone>
        <h1>{t('remota.titulo')}</h1>
        <Notice kind="error">{t('remota.noDisponible')}</Notice>
      </Standalone>
    )
  }
  if (done) {
    return (
      <Standalone>
        <h1>{t('remota.titulo')}</h1>
        <Notice>{t('remota.gracias')}</Notice>
      </Standalone>
    )
  }

  const send = async (content: ResultContent) => {
    await ready
    const body = sealRemoteResult(b64d(info.llave_publica), info.key_id, info.expediente, crypto.randomUUID(), content)
    try {
      await api(`/api/p/${encodeURIComponent(token)}`, { method: 'POST', body })
      setDone(true)
    } catch (e) {
      if (e instanceof ApiError && e.code === 'link_no_disponible') return setGone(true)
      throw new Error(e instanceof ApiError && e.status === 429 ? t('remota.muchosIntentos') : t('app.error'), { cause: e })
    }
  }

  return (
    <Standalone>
      <h1>{t('remota.titulo')}</h1>
      <p className="detalle">{t('remota.privacidad')}</p>
      <ApplyForm definition={info.definicion} onSubmit={send} level={2} />
    </Standalone>
  )
}
