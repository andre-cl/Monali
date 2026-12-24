import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { Button, Checkbox, Form, Label, Radio, RadioGroup, Text } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Navigate, useNavigate } from 'react-router'

import { ApiError, api } from '../api/client'
import { Standalone } from '../app/pages/Standalone'
import { Status } from '../app/pages/Status'
import { Field, MenuSelect, Notice } from '../ui/forms'
import { newBundle } from './newAccount'
import { PasswordPair } from './PasswordPair'
import { RecoveryKit } from './RecoveryKit'
import { RestoreBackup } from './RestoreBackup'

import '../ui/ui.css'
import { avisarError, mensajeError } from '../ui/avisos'
import { ConfirmIdentity } from './ConfirmIdentity'

interface SetupStatus {
  pendiente: boolean
  paises?: string[]
  pais_predeterminado?: string
}

/** Primer arranque, en dos pasos: la instalación (modo, cifrado, país) y la cuenta de administración. */
export function Setup() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const status = useQuery({ queryKey: ['setup'], queryFn: () => api<SetupStatus>('/api/setup') })
  const [step, setStep] = useState<'instalacion' | 'cuenta'>('instalacion')
  const [token, setToken] = useState('')
  const [organization, setOrganization] = useState('')
  const [mode, setMode] = useState('mono')
  const [encryption, setEncryption] = useState('standard')
  const [country, setCountry] = useState('')
  const [require2fa, setRequire2fa] = useState(true)
  const [name, setName] = useState('')
  const [cedula, setCedula] = useState('')
  const [confirming, setConfirming] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [kit, setKit] = useState<string | null>(null)
  const [restoring, setRestoring] = useState(false)
  const onPassword = useCallback((p: string | null) => setPassword(p), [])

  if (status.isPending) return <Status kind="cargando" />
  if (kit) {
    return (
      <Standalone>
        <RecoveryKit email={email} recoveryText={kit} onDone={() => navigate('/entrar', { replace: true })} />
      </Standalone>
    )
  }
  if (!status.data?.pendiente) return <Navigate to="/entrar" replace />

  const countries = status.data.paises ?? []
  const chosenCountry = country || status.data.pais_predeterminado || countries[0] || ''
  const regionName = new Intl.DisplayNames([i18n.language], { type: 'region' })

  const create = async () => {
    if (!password) return
    setBusy(true)
    try {
      const { bundle, recoveryText } = await newBundle(password)
      await api('/api/setup', {
        method: 'POST',
        body: {
          token: token.trim(),
          organizacion: organization,
          email: email.trim(),
          nombre: name.trim(),
          cedula: cedula.trim(),
          llaves: bundle,
          modo: mode,
          cifrado: encryption,
          pais: chosenCountry || undefined,
          requiere_2fa: require2fa,
        },
      })
      // Sin esto la caché seguiría en «pendiente» y el login devolvería aquí.
      client.setQueryData(['setup'], { pendiente: false })
      setKit(recoveryText)
    } catch (e) {
      setConfirming(false) // lo que el servidor rechace se corrige en el formulario
      if (e instanceof ApiError && e.code === 'token') {
        avisarError(t('bienvenida.tokenMalo'))
        setStep('instalacion') // el token se corrige en el primer paso
      } else avisarError(mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }

  if (restoring) {
    return (
      <Standalone>
        <h1>{t('restaurar.titulo')}</h1>
        <RestoreBackup />
        <Button className="boton-texto" onPress={() => setRestoring(false)}>
          {t('restaurar.volver')}
        </Button>
      </Standalone>
    )
  }

  if (step === 'instalacion') {
    return (
      <Standalone>
        <h1>{t('bienvenida.titulo')}</h1>
        <p>{t('bienvenida.texto')}</p>
        <h2>{t('bienvenida.paso1')}</h2>
        <Form className="form" onSubmit={(e) => (e.preventDefault(), setStep('cuenta'))}>
          <Field label={t('bienvenida.token')} description={t('bienvenida.tokenAyuda')} value={token} onChange={setToken} isRequired autoComplete="off" />
          <Field label={t('bienvenida.organizacion')} value={organization} onChange={setOrganization} isRequired />
          <RadioGroup className="campo opciones" value={mode} onChange={setMode}>
            <Label className="etiqueta-campo">{t('bienvenida.modo')}</Label>
            <Radio value="mono">{t('bienvenida.modoMono')}</Radio>
            <Radio value="multi">{t('bienvenida.modoMulti')}</Radio>
            <Text slot="description">{t('bienvenida.modoAyuda')}</Text>
          </RadioGroup>
          <RadioGroup className="campo opciones" value={encryption} onChange={setEncryption}>
            <Label className="etiqueta-campo">{t('bienvenida.cifrado')}</Label>
            <Radio value="standard" aria-describedby="ayuda-estandar">
              {t('bienvenida.cifradoEstandar')}
            </Radio>
            <p id="ayuda-estandar" className="ayuda-opcion">
              {t('bienvenida.cifradoEstandarAyuda')}
            </p>
            <Radio value="e2e" aria-describedby="ayuda-e2e">
              {t('bienvenida.cifradoE2e')}
            </Radio>
            <p id="ayuda-e2e" className="ayuda-opcion">
              {t('bienvenida.cifradoE2eAyuda')}
            </p>
          </RadioGroup>
          <div className="campo">
            <Checkbox className="casilla" isSelected={require2fa} onChange={setRequire2fa} aria-describedby="ayuda-2fa">
              <span className="caja" aria-hidden="true">
                <svg viewBox="0 0 18 18">
                  <polyline points="3 9.5 7.5 14 15 4.5" />
                </svg>
              </span>
              {t('bienvenida.segundoFactor')}
            </Checkbox>
            <p id="ayuda-2fa" className="ayuda-opcion">
              {t('bienvenida.segundoFactorAyuda')}
            </p>
          </div>
          {countries.length > 0 && (
            <MenuSelect
              label={t('bienvenida.pais')}
              value={chosenCountry}
              options={countries.map((code) => ({ id: code, label: regionName.of(code.toUpperCase()) ?? code }))}
              onChange={setCountry}
              isRequired
            />
          )}
          <Button type="submit" className="boton">
            {t('bienvenida.siguiente')}
          </Button>
        </Form>
        <p>
          {t('restaurar.pregunta')}{' '}
          <Button className="boton-texto" onPress={() => setRestoring(true)}>
            {t('restaurar.abrir')}
          </Button>
        </p>
      </Standalone>
    )
  }

  return (
    <Standalone>
      <h1>{t('bienvenida.titulo')}</h1>
      <h2>{t('bienvenida.paso2')}</h2>
      {confirming && (
        <ConfirmIdentity nombre={name.trim()} cedula={cedula.trim()} busy={busy} onConfirm={() => void create()} onEdit={() => setConfirming(false)} />
      )}
      {/* Oculto y no desmontado: «Modificar» regresa con todo lo escrito, contraseña incluida. */}
      <Form className="form" hidden={confirming} onSubmit={(e) => (e.preventDefault(), setConfirming(true))}>
        <Field label={t('bienvenida.nombre')} value={name} onChange={setName} isRequired autoComplete="name" />
        <Field
          label={t('bienvenida.cedula')}
          value={cedula}
          onChange={setCedula}
          isRequired={mode === 'mono'}
          inputMode="numeric"
          description={mode === 'mono' ? t('bienvenida.cedulaAyuda') : `${t('bienvenida.cedulaAyuda')} ${t('bienvenida.cedulaOpcional')}`}
        />
        <Field label={t('entrar.email')} type="email" value={email} onChange={setEmail} isRequired autoComplete="username" />
        <PasswordPair userInputs={[email, name, organization]} onChange={onPassword} />
        <Notice>{busy ? t('entrar.derivando') : ''}</Notice>
        <div className="acciones">
          <Button className="boton-secundario" onPress={() => setStep('instalacion')} isDisabled={busy}>
            {t('bienvenida.anterior')}
          </Button>
          <Button type="submit" className="boton" isDisabled={busy || !password || !name.trim()}>
            {t('bienvenida.crear')}
          </Button>
        </div>
      </Form>
    </Standalone>
  )
}
