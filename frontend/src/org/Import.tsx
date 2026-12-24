import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '../api/client'
import { useUnlocked } from '../app/session'
import { keyring } from '../crypto/keyring'
import { importar, leer } from '../export/importar'
import { PaqueteError } from '../export/paquete'
import { Field, FileInput, Notice } from '../ui/forms'
import { ImportarCsv, ImportarPdf } from './ImportarArchivos'
import '../ui/ui.css'
import './org.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

/** Importar un paquete Monali en una organización vacía (fase 12c), pacientes desde CSV y PDF
 * masivos (fase 12d). Solo admin. */
export function Import() {
  const { t } = useTranslation()
  const unlocked = useUnlocked()
  const [archivo, setArchivo] = useState<File | null>(null)
  const [frase, setFrase] = useState('')
  const [avance, setAvance] = useState('')
  const [busy, setBusy] = useState(false)

  const run = async () => {
    const yo = keyring.current()
    if (!archivo || !yo) return
    setBusy(true)
    try {
      setAvance(t('importar.abriendo'))
      const abierto = leer(new Uint8Array(await archivo.arrayBuffer()), frase)
      const org = await api<{ propiedad: 'clinic' | 'therapist' }>('/api/org')
      const orgKey = org.propiedad === 'clinic' ? keyring.orgKey() : null
      if (org.propiedad === 'clinic' && !orgKey) throw new Error('sin_llave_org')
      const { sinLlave } = await importar(abierto, yo, orgKey, (n, total) => setAvance(t('importar.progreso', { n, total })))
      avisar(sinLlave ? t('importar.listoSinLlave', { n: sinLlave }) : t('importar.listo'))
    } catch (e) {
      if (e instanceof PaqueteError) avisarError(t(`importar.error.${e.code}`))
      else if (e instanceof ApiError && e.code === 'no_vacia') avisarError(t('importar.error.no_vacia'))
      else avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError && e.detail ? e.detail : t('importar.error.otro'))
    } finally {
      setAvance('')
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="titulo-importar">
      <div className="encabezado">
        <h1 id="titulo-importar">{t('importar.titulo')}</h1>
      </div>
      <p>{t('importar.intro')}</p>
      {!unlocked && <Notice kind="error">{t('exportar.bloqueado')}</Notice>}
      <Form className="form" onSubmit={(e) => (e.preventDefault(), void run())}>
        <div className="campo">
          <label htmlFor="paquete-monali">{t('importar.archivo')}</label>
          <FileInput id="paquete-monali" accept=".monali" onChange={(e) => setArchivo(e.target.files?.[0] ?? null)} />
        </div>
        <Field label={t('importar.frase')} type="password" value={frase} onChange={setFrase} isRequired autoComplete="off" />
        <Button type="submit" className="boton" isDisabled={busy || !unlocked || !archivo || !frase}>
          {t('importar.accion')}
        </Button>
      </Form>
      <div role="status" aria-live="polite">
        {avance && <p>{avance}</p>}
      </div>
      <ImportarCsv />
      <ImportarPdf />
    </section>
  )
}
