import { startRegistration, WebAuthnError } from '@simplewebauthn/browser'
import { useQueryClient } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '../api/client'
import { keyring } from '../crypto/keyring'
import { useMe, type Factor, type Me } from '../app/session'
import '../app/pages/Pages.css'
import { Field, MenuSelect, Notice } from '../ui/forms'
import { ChangePassword } from './ChangePassword'
import { ConfirmIdentity } from './ConfirmIdentity'
import { Sessions } from './Sessions'
import { SecondFactor } from './SignIn'
import { TotpSetup } from './TotpSetup'
import '../ui/ui.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

type Grado = Me['cedulas'][number]['grado']
const POSGRADOS: Grado[] = ['especialidad', 'maestria', 'doctorado']
const MODOS: Me['cedula_documentos'][] = ['todas', 'licenciatura', 'mayor']

/** Nombre y cédula: salen en el encabezado de los PDF y en documentos firmados, así que se fijan una
 *  vez (lo vacío se puede llenar después, también una sola vez). Después solo se agregan posgrados. */
function Profile({ me, onSaved }: { me: Me; onSaved: (m: Me) => void }) {
  const { t } = useTranslation()
  const licenciatura = me.cedulas.find((c) => c.grado === 'licenciatura')?.numero ?? ''
  const [nombre, setNombre] = useState('')
  const [cedula, setCedula] = useState('')
  const [grado, setGrado] = useState<Grado>('maestria')
  const [numero, setNumero] = useState('')
  const [confirming, setConfirming] = useState<'perfil' | 'posgrado' | null>(null)
  const [error, setError] = useState<{ code: string; detail: string } | null>(null)

  const send = async (url: string, body: unknown, done: string) => {
    setError(null)
    try {
      onSaved(await api<Me>(url, { method: 'POST', body }))
      avisar(t(done))
      setCedula('')
      setNumero('')
    } catch (e) {
      // El error de un campo se queda además junto al campo.
      if (e instanceof ApiError) setError({ code: e.code, detail: e.detail })
      avisarError(mensajeError(e, t))
    } finally {
      setConfirming(null)
    }
  }
  const fieldError = (code: string) => (error?.code === code ? error.detail : undefined)
  const finalName = me.nombre || nombre.trim()

  return (
    <section aria-labelledby="titulo-perfil">
      <h2 id="titulo-perfil">{t('cuenta.perfil.titulo')}</h2>
      {(me.nombre || licenciatura) && (
        <dl className="ficha">
          {me.nombre && (
            <>
              <dt>{t('cuenta.perfil.nombre')}</dt>
              <dd>{me.nombre}</dd>
            </>
          )}
          {me.cedulas.map((c) => (
            <Fragment key={c.numero}>
              <dt>{`${t('cuenta.perfil.cedula')} · ${t(`cuenta.perfil.grados.${c.grado}`)}`}</dt>
              <dd>{c.numero}</dd>
            </Fragment>
          ))}
        </dl>
      )}
      {me.nombre && licenciatura ? (
        <p className="ayuda">{t('cuenta.perfil.fijos')}</p>
      ) : confirming === 'perfil' ? (
        <ConfirmIdentity
          nombre={finalName}
          cedula={cedula.trim()}
          onConfirm={() => void send('/api/auth/perfil', { nombre: finalName, cedula: cedula.trim() }, 'cuenta.perfil.listo')}
          onEdit={() => setConfirming(null)}
        />
      ) : (
        <Form className="form" onSubmit={(e) => (e.preventDefault(), setConfirming('perfil'))}>
          {!me.nombre && (
            <Field label={t('cuenta.perfil.nombre')} value={nombre} onChange={setNombre} isRequired autoComplete="name"
              error={fieldError('nombre')} />
          )}
          <Field label={t('cuenta.perfil.cedula')} value={cedula} onChange={setCedula} inputMode="numeric" isRequired={Boolean(me.nombre)}
            description={t('cuenta.perfil.cedulaAyuda')} error={fieldError('cedula')} />
          <Button type="submit" className="boton" isDisabled={!finalName}>{t('cuenta.perfil.guardar')}</Button>
        </Form>
      )}
      {licenciatura && (
        <>
          <h3>{t('cuenta.perfil.posgrados')}</h3>
          <p className="ayuda">{t('cuenta.perfil.posgradosAyuda')}</p>
          {confirming === 'posgrado' ? (
            <ConfirmIdentity
              grado={grado}
              cedula={numero.trim()}
              onConfirm={() => void send('/api/auth/cedulas', { grado, numero: numero.trim() }, 'cuenta.perfil.agregada')}
              onEdit={() => setConfirming(null)}
            />
          ) : (
            <Form className="form" onSubmit={(e) => (e.preventDefault(), setConfirming('posgrado'))}>
              <MenuSelect label={t('cuenta.perfil.grado')} value={grado} onChange={(v) => setGrado(v as Grado)} isRequired
                options={POSGRADOS.map((g) => ({ id: g, label: t(`cuenta.perfil.grados.${g}`) }))} />
              <Field label={t('cuenta.perfil.numero')} value={numero} onChange={setNumero} inputMode="numeric" isRequired
                error={fieldError('cedula') ?? fieldError('repetida')} />
              <Button type="submit" className="boton-secundario">{t('cuenta.perfil.agregar')}</Button>
            </Form>
          )}
          {me.cedulas.length > 1 && (
            <div className="form">
              <MenuSelect label={t('cuenta.perfil.documentos')} value={me.cedula_documentos}
                options={MODOS.map((m) => ({ id: m, label: t(`cuenta.perfil.modos.${m}`) }))}
                onChange={(modo) => void send('/api/auth/cedulas/documentos', { modo }, 'cuenta.perfil.listo')} />
              <p className="ayuda">{t('cuenta.perfil.documentosAyuda')}</p>
            </div>
          )}
        </>
      )}
    </section>
  )
}

/** Mi cuenta: datos profesionales, contraseña, segundo factor y sesiones abiertas (app, passkey, códigos de respaldo). */
export function Account() {
  const { t } = useTranslation()
  const me = useMe().data
  const client = useQueryClient()
  const [adding, setAdding] = useState(false)
  const [codes, setCodes] = useState<string[] | null>(null)
  const [confirming, setConfirming] = useState<string | null>(null)
  const [factorsChanged, setFactorsChanged] = useState(false)
  // Quitar un factor o apagar el 2FA pide probar uno hace poco (ASVS B-07): la acción espera aquí.
  const [pending, setPending] = useState<(() => Promise<void>) | null>(null)
  if (!me) return null

  // Toda llamada que refresca la cuenta cambió un factor: se ofrece cerrar las demás sesiones (V7.4.3).
  const refresh = (updated?: Me) => {
    setFactorsChanged(true)
    if (updated) client.setQueryData(['me'], updated)
    else void client.invalidateQueries({ queryKey: ['me'] })
  }
  const fail = (e: unknown) => avisarError(mensajeError(e, t))
  const guarded = async (action: () => Promise<void>) => {
    try {
      await action()
    } catch (e) {
      if (e instanceof ApiError && e.code === 'reautenticar') setPending(() => action)
      else fail(e)
    }
  }

  const passkey = async () => {
    try {
      const optionsJSON = await api<Parameters<typeof startRegistration>[0]['optionsJSON']>(
        '/api/auth/2fa/passkey/registro/opciones',
        { method: 'POST' },
      )
      const credential = await startRegistration({ optionsJSON })
      refresh(await api<Me>('/api/auth/2fa/passkey/registro', { method: 'POST', body: { credential } }))
      avisar(t('cuenta.listo'))
    } catch (e) {
      // Lo que no viene de la API lo lanzó el navegador: cancelada, sin autenticador o repetida.
      if (e instanceof ApiError) fail(e)
      else if (e instanceof WebAuthnError && e.code === 'ERROR_AUTHENTICATOR_PREVIOUSLY_REGISTERED')
        avisarError(t('cuenta.passkeyYaRegistrada'))
      else avisarError(t('cuenta.passkeyFallo'))
    }
  }

  const backup = async () => {
    try {
      setCodes((await api<{ codigos: string[] }>('/api/auth/2fa/respaldo', { method: 'POST' })).codigos)
      refresh()
    } catch (e) {
      fail(e)
    }
  }

  const toggle = (activo: boolean) =>
    guarded(async () => {
      refresh(await api<Me>('/api/auth/2fa/activar', { method: 'POST', body: { activo } }))
      avisar(t(activo ? 'mensajes.dosPasosActivado' : 'mensajes.dosPasosDesactivado'))
    })

  const remove = (factor: Factor) =>
    guarded(async () => {
      await api('/api/auth/2fa/quitar', { method: 'POST', body: { id: factor.id } })
      setConfirming(null)
      refresh()
      avisar(t('mensajes.factorQuitado'))
    })

  return (
    <section className="pagina" aria-labelledby="titulo-cuenta">
      <h1 id="titulo-cuenta">{t('cuenta.titulo')}</h1>
      <p>
        {me.nombre ? `${me.nombre} · ` : ''}
        {me.email}
      </p>
      <Profile me={me} onSaved={(m) => client.setQueryData(['me'], m)} />
      <ChangePassword me={me} />
      <h2>{t('cuenta.huella')}</h2>
      <p>{t('cuenta.huellaTexto')}</p>
      <p className="llave-kit" aria-label={t('cuenta.huella')}>
        {keyring.fingerprint()}
      </p>
      <h2>{t('cuenta.seguridad')}</h2>
      {me.factores.length === 0 && <Notice>{t('cuenta.sinFactores')}</Notice>}
      <label className="casilla-simple">
        <input
          type="checkbox"
          checked={me.segundo_factor_activo}
          disabled={me.factores.length === 0}
          onChange={(e) => void toggle(e.target.checked)}
        />
        {t('cuenta.pedirFactor')}
      </label>
      <p className="ayuda">{t('cuenta.pedirFactorTexto')}</p>
      {pending && (
        <div role="group" aria-label={t('cuenta.reautenticar')}>
          <Notice>{t('cuenta.reautenticar')}</Notice>
          <SecondFactor
            me={me}
            onDone={(updated) => {
              client.setQueryData(['me'], updated)
              setPending(null)
              void guarded(pending)
            }}
          />
          <Button className="boton-secundario" onPress={() => setPending(null)}>
            {t('app.cancelar')}
          </Button>
        </div>
      )}
      <ul className="factores">
        {me.factores.map((factor) => (
          <li key={factor.id}>
            <span>
              <strong>{t(`cuenta.tipos.${factor.tipo}`)}</strong>
              {factor.nombre ? ` · ${factor.nombre}` : ''}
            </span>
            {confirming === factor.id ? (
              <span className="acciones">
                <span role="alert">{t('cuenta.quitarConfirmar', { nombre: factor.nombre || t(`cuenta.tipos.${factor.tipo}`) })}</span>
                <Button className="boton-peligro" onPress={() => void remove(factor)}>
                  {t('cuenta.quitar')}
                </Button>
                <Button className="boton-secundario" onPress={() => setConfirming(null)}>
                  {t('app.cancelar')}
                </Button>
              </span>
            ) : (
              <Button className="boton-secundario" isDisabled={!me.puede_inscribir_2fa} onPress={() => setConfirming(factor.id)}>
                {t('cuenta.quitar')}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {!me.puede_inscribir_2fa ? (
        <Notice>{t('cuenta.noPermitido')}</Notice>
      ) : adding ? (
        <TotpSetup
          onDone={(updated) => {
            refresh(updated)
            setAdding(false)
            avisar(t('cuenta.listo'))
          }}
        />
      ) : (
        <div className="acciones">
          <Button className="boton" onPress={() => setAdding(true)}>
            {t('cuenta.agregarTotp')}
          </Button>
          <Button className="boton-secundario" onPress={() => void passkey()}>
            {t('cuenta.agregarPasskey')}
          </Button>
          <Button className="boton-secundario" onPress={() => void backup()}>
            {t('cuenta.respaldo')}
          </Button>
        </div>
      )}
      {codes && (
        <>
          <p>{t('cuenta.respaldoTexto')}</p>
          <ul className="codigos">
            {codes.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </>
      )}
      <Sessions suggest={factorsChanged} />
    </section>
  )
}
