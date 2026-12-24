import { startAuthentication } from '@simplewebauthn/browser'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import sodium from 'libsodium-wrappers-sumo'
import { useRef, useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'

import { ApiError, api } from '../api/client'
import { ready } from '../crypto/envelope'
import { keyring } from '../crypto/keyring'
import { createFirstOrgKey } from '../crypto/orgBootstrap'
import { TrustError } from '../crypto/trust'
import { accessKey, b64d, deriveMaster } from '../crypto/keys'
import { ensureSignKey, fetchKeys, useMe, type Me } from '../app/session'
import { Standalone } from '../app/pages/Standalone'
import { Status } from '../app/pages/Status'
import { Field, Notice } from '../ui/forms'
import { afterPaint } from '../ui/paint'
import { TotpSetup } from './TotpSetup'
import { avisarError, mensajeError } from '../ui/avisos'

/**
 * Iniciar sesión: el navegador deriva con Argon2id; al servidor va solo la llave de
 * acceso. La llave de cifrado se queda aquí y abre la privada en cuanto la sesión está verificada.
 */
export function SignIn() {
  const { t } = useTranslation()
  const me = useMe()
  const setup = useQuery({ queryKey: ['setup'], queryFn: () => api<{ pendiente: boolean }>('/api/setup'), retry: false })
  const client = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from ?? '/'
  const master = useRef<Uint8Array | null>(null)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)

  if (me.isPending || setup.isPending) return <Status kind="cargando" />
  // Instalación sin configurar: la primera vez se configura en la bienvenida.
  if (setup.data?.pendiente) return <Navigate to="/bienvenida" replace />
  const session = me.data

  // Con la sesión verificada: abre las llaves con lo ya derivado y entra. Sin lo derivado
  // (recargó en el paso del código) entra igual y la pantalla de bloqueo pide la contraseña.
  const finish = async (verified: Me) => {
    if (master.current) {
      let keys = await fetchKeys()
      keyring.unlockWithMaster(master.current, keys)
      await ensureSignKey(keys)
      // Organización E2E recién creada por el asistente: su primera llave sale de aquí.
      const current = keyring.current()
      if (keys.cifrado === 'e2e' && !keys.organizacion && verified.rol === 'admin' && current) {
        try {
          await createFirstOrgKey(current.privateKey, current.userId)
          keys = await fetchKeys()
          keyring.unlockWithMaster(master.current, keys)
        } catch (e) {
          if (!(e instanceof TrustError)) throw e
          keyring.flag(e.code) // entra, pero sin llave de organización y con el aviso a la vista
        }
      }
      sodium.memzero(master.current)
      master.current = null
    }
    client.setQueryData(['me'], verified)
    navigate(from, { replace: true })
  }

  if (session && !session.requiere_2fa) return <Navigate to={from} replace />

  const signIn = async () => {
    setBusy(true)
    try {
      await afterPaint()
      await ready
      const kdf = await api<{ salt: string; ops: number; mem: number }>(
        `/api/auth/kdf?email=${encodeURIComponent(email.trim())}`,
      )
      master.current = deriveMaster(password, b64d(kdf.salt), kdf.ops, kdf.mem)
      const result = await api<Me>('/api/auth/login', {
        method: 'POST',
        body: { email: email.trim(), password: accessKey(master.current) },
      })
      setPassword('')
      if (result.requiere_2fa) client.setQueryData(['me'], result)
      else await finish(result)
    } catch (e) {
      master.current = null
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError && e.status === 429 ? t('entrar.bloqueado') : e instanceof ApiError ? t('entrar.malas') : t('app.error'))
    } finally {
      setBusy(false)
    }
  }

  if (session?.requiere_2fa) {
    const enroll = session.factores.length === 0
    return (
      <Standalone>
        <h1>{enroll ? t('factor.inscribirTitulo') : t('factor.titulo')}</h1>
        <p>{enroll ? t('factor.inscribirTexto') : t('factor.texto')}</p>
        {enroll ? <TotpSetup onDone={(m) => void finish(m)} /> : <SecondFactor me={session} onDone={(m) => void finish(m)} />}
      </Standalone>
    )
  }

  return (
    <Standalone>
      <h1>{t('entrar.titulo')}</h1>
      <Form className="form" onSubmit={(e) => (e.preventDefault(), void signIn())}>
        <Field label={t('entrar.email')} type="email" autoComplete="username" value={email} onChange={setEmail} isRequired />
        <Field
          label={t('entrar.password')}
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={setPassword}
          isRequired
        />
        <Notice>{busy ? t('entrar.derivando') : ''}</Notice>
        <Button type="submit" className="boton" isDisabled={busy}>
          {t('entrar.entrar')}
        </Button>
      </Form>
      <p className="enlaces-suaves">
        <Link to="/recuperar">{t('entrar.olvide')}</Link>
        <Link to="/acerca">{t('nav.acerca')}</Link>
      </p>
    </Standalone>
  )
}

/** Código o passkey. También lo usa «Mi cuenta» para reautenticar (ASVS B-07). */
export function SecondFactor({ me, onDone }: { me: Me; onDone: (me: Me) => void }) {
  const { t } = useTranslation()
  const [code, setCode] = useState('')
  const hasPasskey = me.factores.some((f) => f.tipo === 'webauthndevice')

  const verify = async () => {
    try {
      onDone(await api<Me>('/api/auth/2fa/verificar', { method: 'POST', body: { codigo: code.replace(/\s/g, '') } }))
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : t('factor.malo'))
    }
  }

  const passkey = async () => {
    try {
      const optionsJSON = await api<Parameters<typeof startAuthentication>[0]['optionsJSON']>('/api/auth/2fa/passkey/opciones', {
        method: 'POST',
      })
      const credential = await startAuthentication({ optionsJSON })
      onDone(await api<Me>('/api/auth/2fa/passkey', { method: 'POST', body: { credential } }))
    } catch {
      avisarError(t('factor.passkeyFallo'))
    }
  }

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void verify())}>
      <Field label={t('factor.codigo')} autoComplete="one-time-code" value={code} onChange={setCode} isRequired />
      <div className="acciones">
        <Button type="submit" className="boton">
          {t('factor.verificar')}
        </Button>
        {hasPasskey && (
          <Button className="boton-secundario" onPress={() => void passkey()}>
            {t('factor.passkey')}
          </Button>
        )}
      </div>
    </Form>
  )
}
