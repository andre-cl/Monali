import { useQuery } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router'

import { ApiError, api } from '../api/client'
import { ready } from '../crypto/envelope'
import { accessKey, b64d, deriveMaster } from '../crypto/keys'
import { Standalone } from '../app/pages/Standalone'
import { Status } from '../app/pages/Status'
import { Field, Notice } from '../ui/forms'
import { afterPaint } from '../ui/paint'
import { newBundle } from './newAccount'
import { PasswordPair } from './PasswordPair'
import { RecoveryKit } from './RecoveryKit'
import { avisarError, mensajeError } from '../ui/avisos'
import { ConfirmIdentity } from './ConfirmIdentity'

interface Preview {
  email: string
  organizacion: string
  rol: string
  tiene_cuenta: boolean
}

export function AcceptInvitation() {
  const { t } = useTranslation()
  const { token = '' } = useParams()
  const navigate = useNavigate()
  const preview = useQuery({
    queryKey: ['invitacion', token],
    queryFn: () => api<Preview>(`/api/org/invitaciones/${encodeURIComponent(token)}`),
    retry: false,
  })
  const [name, setName] = useState('')
  const [cedula, setCedula] = useState('')
  const [confirming, setConfirming] = useState(false)
  const [password, setPassword] = useState<string | null>(null)
  const [existing, setExisting] = useState('')
  const [busy, setBusy] = useState(false)
  const [kit, setKit] = useState<string | null>(null)
  const onPassword = useCallback((p: string | null) => setPassword(p), [])

  if (preview.isPending) return <Status kind="cargando" />
  const invitation = preview.data
  if (!invitation) {
    return (
      <Standalone>
        <h1>{t('entrar.titulo')}</h1>
        <Notice kind="error">{t('invitacion.invalida')}</Notice>
      </Standalone>
    )
  }
  if (kit) {
    return (
      <Standalone>
        <RecoveryKit email={invitation.email} recoveryText={kit} onDone={() => navigate('/entrar', { replace: true })} />
      </Standalone>
    )
  }

  // Quien atiende firma con su cédula; recepción y auditoría no la tienen.
  const clinical = invitation.rol === 'terapeuta' || invitation.rol === 'supervisor'
  const withCedula = clinical || invitation.rol === 'admin'

  const accept = async () => {
    setBusy(true)
    try {
      if (invitation.tiene_cuenta) {
        await afterPaint()
        await ready
        const kdf = await api<{ salt: string; ops: number; mem: number }>(
          `/api/auth/kdf?email=${encodeURIComponent(invitation.email)}`,
        )
        const acceso = accessKey(deriveMaster(existing, b64d(kdf.salt), kdf.ops, kdf.mem))
        await api('/api/org/invitaciones/aceptar', { method: 'POST', body: { token, acceso } })
        navigate('/entrar', { replace: true })
      } else if (password) {
        const { bundle, recoveryText } = await newBundle(password)
        const body = { token, nombre: name.trim(), cedula: withCedula ? cedula.trim() : '', llaves: bundle }
        await api('/api/org/invitaciones/aceptar', { method: 'POST', body })
        setKit(recoveryText)
      }
    } catch (e) {
      setConfirming(false)
      avisarError(e instanceof ApiError && e.status === 401 ? t('entrar.malas') : mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Standalone>
      <h1>{t('invitacion.titulo', { organizacion: invitation.organizacion })}</h1>
      <p>{t('invitacion.rol', { rol: t(`roles.${invitation.rol}`), email: invitation.email })}</p>
      <p>{invitation.tiene_cuenta ? t('invitacion.existente') : t('invitacion.nueva')}</p>
      {confirming && (
        <ConfirmIdentity
          nombre={name.trim()}
          cedula={withCedula ? cedula.trim() : undefined}
          busy={busy}
          onConfirm={() => void accept()}
          onEdit={() => setConfirming(false)}
        />
      )}
      {/* Cuenta nueva: antes de crearla se revisan nombre y cédula, que ya no cambian. Oculto y no
          desmontado para que «Modificar» regrese con la contraseña escrita. */}
      <Form
        className="form"
        hidden={confirming}
        onSubmit={(e) => (e.preventDefault(), invitation.tiene_cuenta ? void accept() : setConfirming(true))}
      >
        {invitation.tiene_cuenta ? (
          <Field label={t('entrar.password')} type="password" autoComplete="current-password" value={existing} onChange={setExisting} isRequired />
        ) : (
          <>
            <Field label={t('bienvenida.nombre')} value={name} onChange={setName} isRequired autoComplete="name" />
            {withCedula && (
              <Field
                label={t('bienvenida.cedula')}
                value={cedula}
                onChange={setCedula}
                isRequired={clinical}
                inputMode="numeric"
                description={clinical ? t('bienvenida.cedulaAyuda') : `${t('bienvenida.cedulaAyuda')} ${t('bienvenida.cedulaOpcional')}`}
              />
            )}
            <PasswordPair userInputs={[invitation.email, name, invitation.organizacion]} onChange={onPassword} />
          </>
        )}
        <Notice>{busy ? t('entrar.derivando') : ''}</Notice>
        <Button type="submit" className="boton" isDisabled={busy || (!invitation.tiene_cuenta && (!password || !name.trim()))}>
          {t('invitacion.aceptar')}
        </Button>
      </Form>
    </Standalone>
  )
}
