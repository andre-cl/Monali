import { useCallback, useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'

import { ApiError, api } from '../api/client'
import { openSealed, ready } from '../crypto/envelope'
import { b64d, b64e, decodeRecovery, openWithRecovery, recoveryVerifier } from '../crypto/keys'
import { Standalone } from '../app/pages/Standalone'
import { Field, Notice } from '../ui/forms'
import { newBundle } from './newAccount'
import { PasswordPair } from './PasswordPair'
import { RecoveryKit } from './RecoveryKit'
import { avisarError, mensajeError } from '../ui/avisos'

interface Opened {
  verifier: string
  challenge: string
  keypair: { publicKey: Uint8Array; privateKey: Uint8Array }
}

/**
 * Recuperar con el kit (dos pasos): el servidor entrega la privada cifrada con la llave del kit y
 * un reto sellado a la pública. Aquí se abren; luego va un paquete nuevo con el MISMO par de
 * llaves (lo cifrado sigue abriéndose), contraseña nueva y un kit nuevo.
 */
export function Recover() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [kitText, setKitText] = useState('')
  const [opened, setOpened] = useState<Opened | null>(null)
  const [password, setPassword] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [newKit, setNewKit] = useState<string | null>(null)
  const onPassword = useCallback((p: string | null) => setPassword(p), [])

  const start = async () => {
    setBusy(true)
    try {
      await ready
      const recoveryKey = decodeRecovery(kitText)
      const verifier = recoveryVerifier(recoveryKey)
      const step = await api<{ recuperacion: string; reto: string }>('/api/auth/recuperar/inicio', {
        method: 'POST',
        body: { email: email.trim(), verificador: verifier },
      })
      const keypair = openWithRecovery(recoveryKey, b64d(step.recuperacion))
      const challenge = b64e(openSealed(keypair.publicKey, keypair.privateKey, b64d(step.reto)))
      setOpened({ verifier, challenge, keypair })
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError && e.status === 429 ? t('entrar.bloqueado') : t('recuperar.mala'))
    } finally {
      setBusy(false)
    }
  }

  const finish = async () => {
    if (!opened || !password) return
    setBusy(true)
    try {
      const { bundle, recoveryText } = await newBundle(password, opened.keypair)
      await api('/api/auth/recuperar', {
        method: 'POST',
        body: { email: email.trim(), verificador: opened.verifier, reto: opened.challenge, llaves: bundle },
      })
      setNewKit(recoveryText)
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError ? t('recuperar.mala') : t('app.error'))
    } finally {
      setBusy(false)
    }
  }

  if (newKit) {
    return (
      <Standalone>
        <RecoveryKit email={email} recoveryText={newKit} onDone={() => navigate('/entrar', { replace: true })} />
      </Standalone>
    )
  }

  return (
    <Standalone>
      <h1>{opened ? t('recuperar.nuevaTitulo') : t('recuperar.titulo')}</h1>
      {!opened && <p>{t('recuperar.texto')}</p>}
      <Form className="form" onSubmit={(e) => (e.preventDefault(), void (opened ? finish() : start()))}>
        {opened ? (
          <PasswordPair userInputs={[email]} onChange={onPassword} />
        ) : (
          <>
            <Field label={t('entrar.email')} type="email" autoComplete="username" value={email} onChange={setEmail} isRequired />
            <Field label={t('recuperar.kit')} value={kitText} onChange={setKitText} isRequired autoComplete="off" spellCheck="false" />
          </>
        )}
        <Notice>{busy ? t('entrar.derivando') : ''}</Notice>
        <Button type="submit" className="boton" isDisabled={busy || (opened !== null && !password)}>
          {opened ? t('recuperar.guardar') : t('recuperar.seguir')}
        </Button>
      </Form>
    </Standalone>
  )
}
