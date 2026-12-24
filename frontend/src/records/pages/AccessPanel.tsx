import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../../api/client'
import { keyring } from '../../crypto/keyring'
import { TrustError, trustedPublic, type Recipient } from '../../crypto/trust'
import { grantFor } from '../client'
import type { RecordDetail } from '../useRecord'
import { writeError } from './errors'
import { avisar, avisarError } from '../../ui/avisos'

interface Colleague extends Recipient {
  nombre: string
  huella: string | null
}

/** Compartir (interconsulta) y quitar acceso: solo el responsable o un administrador. */
export function AccessPanel({ detail, latest }: { detail: RecordDetail; latest: { keyId: string; key: Uint8Array } | null }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const me = keyring.current()
  const [target, setTarget] = useState('')
  const colleagues = useQuery({
    queryKey: ['publicas'],
    queryFn: () => api<Colleague[]>('/api/crypto/publicas'),
    enabled: detail.acceso !== null,
  })
  if (detail.acceso === null) return <p className="detalle">{t('expediente.soloResponsable')}</p>
  const name = (id: number) => (id === me?.userId ? t('expediente.tu') : (colleagues.data?.find((c) => c.usuario === id)?.nombre ?? `#${id}`))
  const candidates = colleagues.data?.filter((c) => !detail.acceso!.includes(c.usuario)) ?? []

  const refresh = () => client.invalidateQueries({ queryKey: ['expediente', detail.uid] })
  const share = async () => {
    const colleague = candidates.find((c) => String(c.usuario) === target)
    if (!colleague || !latest || !me) return
    try {
      const body = grantFor(latest.key, latest.keyId, colleague.usuario, trustedPublic(colleague), me.privateKey)
      await api(`/api/expedientes/${detail.uid}/acceso`, { method: 'POST', body })
      setTarget('')
      avisar(t('mensajes.accesoDado'))
    } catch (e) {
      avisarError(e instanceof TrustError ? t(`confianza.${e.code}`) : writeError(e, t))
    } finally {
      await refresh()
    }
  }
  const revoke = async (userId: number) => {
    try {
      await api(`/api/expedientes/${detail.uid}/acceso/${userId}`, { method: 'DELETE' })
      avisar(t('mensajes.accesoQuitado'))
    } catch (e) {
      avisarError(writeError(e, t))
    } finally {
      await refresh()
    }
  }

  return (
    <>
      <ul className="lista-simple">
        {detail.acceso.map((id) => (
          <li key={id}>
            <span>{name(id)}</span>
            {id !== detail.responsable && (
              <Button className="boton-secundario" onPress={() => void revoke(id)}>
                {t('expediente.quitarAcceso')}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {candidates.length > 0 && latest && (
        <div className="campo">
          <label htmlFor="compartir">{t('expediente.compartir')}</label>
          <select id="compartir" value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="" />
            {candidates.map((c) => (
              <option key={c.usuario} value={c.usuario}>
                {c.nombre || `#${c.usuario}`}
              </option>
            ))}
          </select>
          <Button className="boton-secundario" isDisabled={!target} onPress={() => void share()}>
            {t('expediente.compartirBoton')}
          </Button>
        </div>
      )}
    </>
  )
}
