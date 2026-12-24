import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { Field } from '../ui/forms'
import { MIN_LENGTH, checkPassword, type Strength } from './password'

interface Props {
  userInputs: string[]
  onChange: (password: string | null) => void // null mientras no sea válida
}

/** Contraseña nueva + repetir, con la revisión de fuerza (zxcvbn) antes de dejar seguir. */
export function PasswordPair({ userInputs, onChange }: Props) {
  const { t, i18n } = useTranslation()
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [strength, setStrength] = useState<{ for: string; result: Strength } | null>(null)
  const inputsKey = userInputs.join('|')

  useEffect(() => {
    if (!password) return
    let cancelled = false
    const timer = setTimeout(() => {
      void checkPassword(password, inputsKey.split('|'), i18n.language).then(
        (result) => !cancelled && setStrength({ for: password, result }),
      )
    }, 250)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [password, inputsKey, i18n.language])

  // Solo cuenta la evaluación de ESTA contraseña, no la de lo que estaba escrito antes.
  const current = strength?.for === password ? strength.result : null
  const valid = Boolean(current?.ok) && password === repeat
  useEffect(() => onChange(valid ? password : null), [valid, password, onChange])

  const message = !password
    ? t('clave.consejo')
    : password.length < MIN_LENGTH
      ? t('clave.corta', { n: MIN_LENGTH })
      : current === null
        ? t('clave.revisando')
        : current.ok
          ? t('clave.fuerte')
          : [t('clave.debil'), current.warning, ...current.suggestions].filter(Boolean).join(' ')

  return (
    <>
      <Field label={t('clave.nueva')} type="password" autoComplete="new-password" value={password} onChange={setPassword} isRequired />
      <div className="fuerza" data-ok={Boolean(current?.ok)}>
        <div className="fuerza-barra" role="meter" aria-label={t('clave.medidor')} aria-valuemin={0} aria-valuemax={4} aria-valuenow={current?.score ?? 0}>
          {[1, 2, 3, 4].map((n) => (
            <span key={n} data-lleno={(current?.score ?? 0) >= n} />
          ))}
        </div>
        <p className="fuerza-texto" aria-live="polite">
          {message}
        </p>
      </div>
      <Field
        label={t('clave.repetir')}
        type="password"
        autoComplete="new-password"
        value={repeat}
        onChange={setRepeat}
        isRequired
        error={repeat && repeat !== password ? t('clave.noCoinciden') : undefined}
      />
    </>
  )
}
