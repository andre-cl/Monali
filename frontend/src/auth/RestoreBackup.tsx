import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'

import { ApiError, api } from '../api/client'
import type { BackupFile } from '../org/Backups'
import { formatDateTime } from '../ui/format'
import { Field, MenuSelect, Notice } from '../ui/forms'
import { avisarError, mensajeError } from '../ui/avisos'

/** Primer arranque: restaurar un respaldo del destino configurado en vez de crear una organización. */
export function RestoreBackup() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const [token, setToken] = useState('')
  const [files, setFiles] = useState<BackupFile[] | null>(null)
  const [name, setName] = useState('')
  const [phrase, setPhrase] = useState('')
  const [busy, setBusy] = useState(false)

  const call = async (work: () => Promise<void>) => {
    setBusy(true)
    try {
      await work()
    } catch (e) {
      avisarError(e instanceof ApiError && e.code === 'token' ? t('bienvenida.tokenMalo') : mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }
  const search = () =>
    call(async () => {
      const found = await api<{ archivos: BackupFile[]; error: string }>('/api/respaldos/bienvenida', { method: 'POST', body: { token: token.trim() } })
      if (found.error) avisarError(found.error)
      setFiles(found.archivos)
      setName(found.archivos[0]?.nombre ?? '') // vienen del más nuevo al más viejo
    })
  const restore = () =>
    call(async () => {
      await api('/api/respaldos/bienvenida/restaurar', { method: 'POST', body: { token: token.trim(), nombre: name, frase: phrase } })
      client.setQueryData(['setup'], { pendiente: false })
      navigate('/entrar', { replace: true })
    })

  return (
    <>
      <p>{t('restaurar.texto')}</p>
      <Form className="form" onSubmit={(e) => (e.preventDefault(), void (files ? restore() : search()))}>
        <Field label={t('bienvenida.token')} description={t('bienvenida.tokenAyuda')} value={token} onChange={setToken} isRequired autoComplete="off" />
        {files === null ? (
          <Button type="submit" className="boton" isDisabled={busy}>
            {t('restaurar.buscar')}
          </Button>
        ) : files.length === 0 ? (
          <Notice kind="error">{t('restaurar.ninguno')}</Notice>
        ) : (
          <>
            <MenuSelect
              label={t('restaurar.respaldo')}
              value={name}
              onChange={setName}
              isRequired
              options={files.map((f) => ({ id: f.nombre, label: `${formatDateTime(f.fecha)} · ${f.nombre}` }))}
            />
            <Field label={t('respaldos.frase')} type="password" value={phrase} onChange={setPhrase} isRequired autoComplete="off" />
            <Notice>{busy ? t('restaurar.trabajando') : ''}</Notice>
            <Button type="submit" className="boton" isDisabled={busy || !name || !phrase}>
              {t('restaurar.restaurar')}
            </Button>
          </>
        )}
      </Form>
    </>
  )
}
