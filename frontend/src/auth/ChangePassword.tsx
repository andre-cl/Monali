import { useCallback, useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError } from '../api/client'
import { CryptoError } from '../crypto/envelope'
import type { Me } from '../app/session'
import { Field, Notice } from '../ui/forms'
import { changePassword } from './newAccount'
import { PasswordPair } from './PasswordPair'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

/** Cambio con la contraseña actual (ASVS B-01): el kit de recuperación sigue sirviendo. */
export function ChangePassword({ me }: { me: Me }) {
  const { t } = useTranslation()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState<string | null>(null)
  const [round, setRound] = useState(0) // vacía los campos al terminar
  const [busy, setBusy] = useState(false)
  const onNext = useCallback((p: string | null) => setNext(p), [])

  const save = async () => {
    if (!next) return
    setBusy(true)
    try {
      await changePassword(current, next)
      setCurrent('')
      setRound((r) => r + 1)
      avisar(t('cuenta.contrasena.listo'))
    } catch (e) {
      const wrong = e instanceof CryptoError || (e instanceof ApiError && e.code === 'actual')
      avisarError(wrong ? t('cuenta.contrasena.actualMala') : mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void save())}>
      <h2>{t('cuenta.contrasena.titulo')}</h2>
      <Field label={t('cuenta.contrasena.actual')} type="password" value={current} onChange={setCurrent} isRequired autoComplete="current-password" />
      <PasswordPair key={round} userInputs={[me.email, me.nombre]} onChange={onNext} />
      <Notice>{busy ? t('entrar.derivando') : ''}</Notice>
      <Button type="submit" className="boton" isDisabled={busy || !next || !current}>
        {t('cuenta.contrasena.guardar')}
      </Button>
    </Form>
  )
}
