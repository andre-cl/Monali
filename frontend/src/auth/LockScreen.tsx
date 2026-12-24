import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ready } from '../crypto/envelope'
import { keyring } from '../crypto/keyring'
import { ensureSignKey, fetchKeys, useSignOut } from '../app/session'
import { Standalone } from '../app/pages/Standalone'
import { ApiError } from '../api/client'
import { Field, Notice } from '../ui/forms'
import { afterPaint } from '../ui/paint'
import { avisarError, mensajeError } from '../ui/avisos'

/** Llaves cerradas (inactividad o recarga) con la sesión viva: solo pide la contraseña. */
export function LockScreen({ email }: { email: string }) {
  const { t } = useTranslation()
  const signOut = useSignOut()
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)

  const unlock = async () => {
    setBusy(true)
    try {
      const keys = await fetchKeys()
      await afterPaint()
      await ready
      keyring.unlockWithPassword(password, keys)
      setPassword('')
      await ensureSignKey(keys)
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : t('bloqueo.mala'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Standalone>
      <h1>{t('bloqueo.titulo')}</h1>
      <p>{t('bloqueo.texto')}</p>
      <Form className="form" onSubmit={(e) => (e.preventDefault(), void unlock())}>
        <input type="email" name="username" autoComplete="username" value={email} readOnly hidden />
        <Field label={t('entrar.password')} type="password" autoComplete="current-password" value={password} onChange={setPassword} isRequired autoFocus />
        <Notice>{busy ? t('entrar.derivando') : ''}</Notice>
        <div className="acciones">
          <Button type="submit" className="boton" isDisabled={busy}>
            {t('bloqueo.abrir')}
          </Button>
          <Button className="boton-secundario" onPress={() => void signOut()}>
            {t('app.salir')}
          </Button>
        </div>
      </Form>
      {/* Recuperar cambia la contraseña de la cuenta: primero se sale de esta sesión. */}
      <p className="enlaces-suaves">
        <a href="/recuperar" onClick={(e) => (e.preventDefault(), void signOut('/recuperar'))}>
          {t('entrar.olvide')}
        </a>
      </p>
    </Standalone>
  )
}
