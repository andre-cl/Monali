import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { b64e } from '../crypto/keys'
import { useLabel } from '../notes/label'
import { remoteKeypair } from '../records/client'
import { writeError } from '../records/pages/errors'
import { formatDate } from '../ui/format'
import { Notice } from '../ui/forms'
import { testsQuery, type TestOut } from './types'
import { avisar, avisarError } from '../ui/avisos'

interface LinkOut {
  uid: string
  prueba: number
  caduca: string
}

const DAYS = [1, 3, 7, 14, 30]

interface Props {
  uid: string
  /** Sin prueba o sin llave solo se listan los pendientes, para revocarlos (el expediente, fase 8d). */
  latest?: { keyId: string; key: Uint8Array } | null
  test?: TestOut
  /** La cita en que se manda: el resultado queda ligado a ella. */
  cita?: string
}

/** Enviar una prueba por link de un solo uso. El par X25519 del link sale de la llave
 * del expediente: aquí solo se manda la pública. El link se muestra una sola vez. */
export function RemoteLinks({ uid, latest, test, cita }: Props) {
  const { t } = useTranslation()
  const label = useLabel()
  const client = useQueryClient()
  const tests = useQuery(testsQuery).data ?? []
  const links = useQuery({
    queryKey: ['links-pruebas', uid],
    queryFn: () => api<{ activa: boolean; links: LinkOut[] }>(`/api/expedientes/${uid}/pruebas/links`),
    staleTime: 0, // el paciente lo gasta en cualquier momento
  })
  const [days, setDays] = useState(7)
  const [created, setCreated] = useState({ url: '', solo_red_local: false })
  const { url } = created
  if (!links.data?.activa) return null

  const create = async () => {
    if (!test || !latest) return
    const linkUid = crypto.randomUUID()
    const { publicKey } = remoteKeypair(latest.key, linkUid)
    const body = { uid: linkUid, prueba: test.id, key_id: latest.keyId, llave_publica: b64e(publicKey), dias: days, cita }
    try {
      setCreated(await api<typeof created>(`/api/expedientes/${uid}/pruebas/links`, { method: 'POST', body }))
      avisar(t('mensajes.enlaceCreado'))
    } catch (e) {
      avisarError(writeError(e, t))
    }
    await client.invalidateQueries({ queryKey: ['links-pruebas', uid] })
  }

  const revoke = async (link: string) => {
    await api(`/api/expedientes/${uid}/pruebas/links/${link}`, { method: 'DELETE' })
    avisar(t('pruebas.linkRevocado'))
    await client.invalidateQueries({ queryKey: ['links-pruebas', uid] })
  }

  const nameOf = (id: number) => label(tests.find((x) => x.id === id)?.nombre)
  const canCreate = Boolean(test && latest)
  if (!canCreate && links.data.links.length === 0) return null

  return (
    <section className="links-remotos" aria-labelledby="links-remotos">
      <h2 id="links-remotos">{t('pruebas.aplicacionRemota')}</h2>
      {canCreate && (
        <div className="elegir-prueba">
          <div className="campo">
            <label htmlFor="link-caducidad">{t('pruebas.caducidad')}</label>
            <select id="link-caducidad" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {DAYS.map((d) => (
                <option key={d} value={d}>
                  {t('pruebas.dias', { count: d })}
                </option>
              ))}
            </select>
          </div>
          <Button className="boton-secundario" isDisabled={!test} onPress={() => void create()}>
            {t('pruebas.enviarLink')}
          </Button>
        </div>
      )}
      {url && (
        <div className="aviso-ical">
          <p>{t('pruebas.linkUnaVez')}</p>
          <label htmlFor="link-url">{t('pruebas.link')}</label>
          <input id="link-url" readOnly value={url} onFocus={(e) => e.target.select()} />
          <button
            type="button"
            className="boton-secundario"
            onClick={() => void navigator.clipboard?.writeText(url).then(() => avisar(t('pruebas.copiado')))}
          >
            {t('pruebas.copiar')}
          </button>
          <Notice>{created.solo_red_local && t('pruebas.soloRedLocal')}</Notice>
        </div>
      )}
      {links.data.links.length > 0 && (
        <>
          <h3>{t('pruebas.linksPendientes')}</h3>
          <ul className="lista-simple">
            {links.data.links.map((l) => (
              <li key={l.uid}>
                <span>
                  <strong>{nameOf(l.prueba)}</strong>
                  <span className="detalle"> · {t('pruebas.caduca', { fecha: formatDate(l.caduca) })}</span>
                </span>
                <Button className="boton-secundario" aria-label={t('pruebas.revocarDe', { prueba: nameOf(l.prueba) })} onPress={() => void revoke(l.uid)}>
                  {t('pruebas.revocar')}
                </Button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
