import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { formatDateTime, formatSize } from '../ui/format'
import { Empty, Field, Notice, Skeleton } from '../ui/forms'
import '../ui/ui.css'
import './org.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

export interface BackupFile {
  nombre: string
  tamano: number
  fecha: string
}

interface BackupStatus {
  destino: string
  llave: boolean
  archivos: BackupFile[]
  error: string
}

/** Respaldos de toda la instalación (solo admin): frase, «Respaldar ahora» y la lista del destino. */
export function Backups() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const status = useQuery({ queryKey: ['respaldos'], queryFn: () => api<BackupStatus>('/api/respaldos') })
  const [phrase, setPhrase] = useState('')
  const [repeat, setRepeat] = useState('')
  const [busy, setBusy] = useState(false)

  const run = async (work: () => Promise<string>) => {
    setBusy(true)
    try {
      avisar(await work())
      await client.invalidateQueries({ queryKey: ['respaldos'] })
    } catch (e) {
      avisarError(mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }
  const savePhrase = () => {
    if (phrase !== repeat) return avisarError(t('respaldos.noCoinciden'))
    void run(async () => {
      await api('/api/respaldos/frase', { method: 'POST', body: { frase: phrase } })
      setPhrase('')
      setRepeat('')
      return t('respaldos.fraseGuardada')
    })
  }
  const backupNow = () =>
    void run(async () => {
      await api('/api/respaldos', { method: 'POST' })
      return t('respaldos.encolado')
    })

  const data = status.data
  return (
    <section aria-labelledby="titulo-respaldos">
      <div className="encabezado">
        <h1 id="titulo-respaldos">{t('respaldos.titulo')}</h1>
      </div>
      <p>{t('respaldos.intro')}</p>
      {!data ? (
        <Skeleton rows={3} />
      ) : (
        <>
          {data.destino ? <p>{t('respaldos.destino', { destino: data.destino })}</p> : <Notice kind="error">{t('respaldos.sinDestino')}</Notice>}
          <p>{t('respaldos.llaveMaestra')}</p>

          <h2>{t(data.llave ? 'respaldos.cambiarFrase' : 'respaldos.ponerFrase')}</h2>
          <p>{t('respaldos.fraseAyuda')}</p>
          <Form className="form" onSubmit={(e) => (e.preventDefault(), savePhrase())}>
            <Field label={t('respaldos.frase')} type="password" value={phrase} onChange={setPhrase} isRequired minLength={12} autoComplete="new-password" />
            <Field label={t('respaldos.repite')} type="password" value={repeat} onChange={setRepeat} isRequired autoComplete="new-password" />
            <Button type="submit" className="boton-secundario" isDisabled={busy}>
              {t('respaldos.guardarFrase')}
            </Button>
          </Form>

          <p>
            <Button className="boton" isDisabled={busy || !data.destino || !data.llave} onPress={backupNow}>
              {t('respaldos.ahora')}
            </Button>
          </p>

          <h2>{t('respaldos.lista')}</h2>
          <Notice kind="error">{data.error}</Notice>
          {data.archivos.length === 0 ? (
            <Empty>{t('respaldos.vacio')}</Empty>
          ) : (
            <table className="tabla">
              <thead>
                <tr>
                  <th scope="col">{t('respaldos.fecha')}</th>
                  <th scope="col">{t('respaldos.archivo')}</th>
                  <th scope="col">{t('respaldos.tamano')}</th>
                </tr>
              </thead>
              <tbody>
                {data.archivos.map((a) => (
                  <tr key={a.nombre}>
                    <td>{formatDateTime(a.fecha)}</td>
                    <td>{a.nombre}</td>
                    <td>{formatSize(a.tamano)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  )
}
