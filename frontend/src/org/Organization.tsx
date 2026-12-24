import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { useLocations, useOrg } from '../agenda/data'
import { api } from '../api/client'
import { PencilIcon } from '../app/icons'
import type { Role } from '../app/nav'
import { useMe } from '../app/session'
import { keyring } from '../crypto/keyring'
import { formatDateTime, zoneLabel } from '../ui/format'
import { Empty, FileInput, LoadError, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import '../ui/ui.css'
import '../agenda/agenda.css'
import { AA, TEXTO_SOBRE_MARCA, contraste } from './contraste'
import './org.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface Member {
  id: number
  usuario: number
  email: string
  nombre: string
  rol: Role
}
interface PublicKey {
  usuario: number
  nombre: string
  huella: string | null
}

const ROLES: readonly Role[] = ['admin', 'terapeuta', 'recepcionista', 'supervisor', 'auditor']
const submit = (fn: () => void) => (e: FormEvent) => {
  e.preventDefault()
  fn()
}

/** Organización: datos y zona horaria, consultorios y salas, miembros, invitaciones y huellas. */
export function Organization() {
  const { t } = useTranslation()
  const me = useMe()
  const readOnly = useReadOnly()
  const rol = me.data?.rol
  const admin = rol === 'admin' && !readOnly
  // Misma query que Settings; en «un solo profesionista» no hay colegas que gestionar.
  const multi = useQuery({ queryKey: ['org', 'completa'], queryFn: () => api<{ modo: string }>('/api/org') }).data?.modo === 'multi'
  return (
    <section aria-labelledby="titulo-org" className="organizacion">
      <div className="encabezado">
        <h1 id="titulo-org">{t('org.titulo')}</h1>
      </div>
      <Settings admin={admin} />
      {admin && <Brand />}
      <Locations admin={admin} />
      {multi && rol && ['admin', 'supervisor', 'auditor'].includes(rol) && <Members admin={admin} />}
      {multi && rol && ['admin', 'terapeuta'].includes(rol) && <Fingerprints />}
    </section>
  )
}

function Settings({ admin }: { admin: boolean }) {
  const { t, i18n } = useTranslation()
  const client = useQueryClient()
  const org = useOrg()
  const [draft, setDraft] = useState<Record<string, string | boolean> | null>(null)
  // Pasar de mono a multi pide dos confirmaciones: 0 = ninguna, 1 = primera, 2 = segunda.
  const [step, setStep] = useState(0)
  const full = useQuery({
    queryKey: ['org', 'completa'],
    queryFn: () => api<{ nombre: string; modo: string; requiere_2fa: boolean; propiedad: string; zona_horaria: string }>('/api/org'),
  })
  // Ordenadas por como se leen («Mexico City — …»); unas 400, así que una vez por idioma.
  const zones = useMemo(
    () =>
      Intl.supportedValuesOf('timeZone')
        .map((z) => [z, zoneLabel(z)] as const)
        .sort((a, b) => a[1].localeCompare(b[1])),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [i18n.language],
  )
  const failed = [full, org].find((q) => q.isError)
  if (failed) return <LoadError error={failed.error} onRetry={() => void failed.refetch()} />
  if (!full.data || !org.data) return <Skeleton />
  const shown = { ...full.data, ...draft }
  const here = Intl.DateTimeFormat().resolvedOptions().timeZone
  const set = (k: string, v: string | boolean) => setDraft({ ...draft, [k]: v })
  const switching = full.data.modo === 'mono' && shown.modo === 'multi'

  const save = async () => {
    try {
      await api('/api/org', { method: 'PATCH', body: draft })
      setDraft(null)
      setStep(0)
      // El modo viaja en la sesión: el riel y lo de compartir dependen de él.
      await Promise.all([client.invalidateQueries({ queryKey: ['org'] }), client.invalidateQueries({ queryKey: ['me'] })])
      avisar(t('org.guardado'))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  if (!admin)
    return (
      <>
        <h2 className="seccion-titulo">{t('org.datos')}</h2>
        <dl className="ficha">
          <dt>{t('org.nombre')}</dt>
          <dd>{shown.nombre}</dd>
          <dt>{t('org.zona')}</dt>
          <dd>{zoneLabel(String(shown.zona_horaria))}</dd>
          <dt>{t('org.modo')}</dt>
          <dd>{t(`org.modos.${shown.modo}`)}</dd>
        </dl>
      </>
    )

  return (
    <>
      <h2 className="seccion-titulo">{t('org.datos')}</h2>
      <form className="form forma-org" onSubmit={submit(() => (switching ? setStep(1) : void save()))}>
        <div className="campo">
          <label htmlFor="org-nombre">{t('org.nombre')}</label>
          <input id="org-nombre" required value={String(shown.nombre)} onChange={(e) => set('nombre', e.target.value)} />
        </div>
        <div className="campo">
          <label htmlFor="org-zona">{t('org.zona')}</label>
          <select id="org-zona" value={String(shown.zona_horaria)} onChange={(e) => set('zona_horaria', e.target.value)}>
            <optgroup label={t('org.zonaSugerida')}>
              <option value={here}>{zoneLabel(here)}</option>
            </optgroup>
            <optgroup label={t('org.zonaTodas')}>
              {zones.map(([z, name]) => (
                <option key={z} value={z}>
                  {name}
                </option>
              ))}
            </optgroup>
          </select>
          <p className="ayuda">{t('org.zonaAyuda')}</p>
        </div>
        <div className="campo">
          <label htmlFor="org-modo">{t('org.modo')}</label>
          <select
            id="org-modo"
            value={String(shown.modo)}
            onChange={(e) => {
              setStep(0)
              set('modo', e.target.value)
            }}
          >
            <option value="mono">{t('org.modos.mono')}</option>
            <option value="multi">{t('org.modos.multi')}</option>
          </select>
        </div>
        {switching ? (
          <fieldset className="campo">
            <legend>{t('org.propiedadPregunta')}</legend>
            {(['clinic', 'therapist'] as const).map((p) => (
              <label key={p} className="casilla-simple">
                <input type="radio" name="org-propiedad" checked={draft?.propiedad === p} onChange={() => set('propiedad', p)} />
                {t(`org.propiedades.${p}`)}
              </label>
            ))}
            <p className="ayuda">{t('org.propiedadAyuda')}</p>
          </fieldset>
        ) : (
          shown.modo === 'multi' && (
            <div className="campo">
              <label htmlFor="org-propiedad">{t('org.propiedad')}</label>
              <select id="org-propiedad" value={String(shown.propiedad)} onChange={(e) => set('propiedad', e.target.value)}>
                <option value="clinic">{t('org.propiedades.clinic')}</option>
                <option value="therapist">{t('org.propiedades.therapist')}</option>
              </select>
              <p className="ayuda">{t('org.propiedadAyuda')}</p>
            </div>
          )
        )}
        <label className="casilla-simple">
          <input type="checkbox" checked={Boolean(shown.requiere_2fa)} onChange={(e) => set('requiere_2fa', e.target.checked)} />
          {t('org.requiere2fa')}
        </label>
        <p className="ayuda">{t('org.requiere2faAyuda')}</p>
        <button type="submit" className="boton" disabled={draft === null || (switching && !draft.propiedad) || step > 0}>
          {t('org.guardar')}
        </button>
        {step > 0 && (
          <div role="alert">
            <p>{step === 1 ? t('org.confirmarMulti1', { quien: t(`org.propiedades.${shown.propiedad}`) }) : t('org.confirmarMulti2')}</p>
            <span className="acciones">
              <button type="button" className="boton-peligro" onClick={() => (step === 1 ? setStep(2) : void save())}>
                {step === 1 ? t('org.siContinuar') : t('org.siCambiarModo')}
              </button>
              <button type="button" className="boton-secundario" onClick={() => setStep(0)}>
                {t('app.cancelar')}
              </button>
            </span>
          </div>
        )}
      </form>
    </>
  )
}

const MORADO = '#6f4fb5' // --muro de theme.css: lo que se ve sin color de marca

/** Imagen de la organización (fase 12e): color del menú con contraste AA y logo PNG/JPEG. */
function Brand() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const full = useQuery({ queryKey: ['org', 'completa'], queryFn: () => api<{ nombre: string; color: string; logo: boolean }>('/api/org') })
  const [color, setColor] = useState<string | null>(null)
  if (!full.data) return null
  const shown = color ?? (full.data.color || MORADO)
  const ratio = contraste(shown, TEXTO_SOBRE_MARCA)

  const send = async (path: string, init: { method: string; body?: unknown }, done: string) => {
    try {
      await api(path, init)
      setColor(null)
      await Promise.all([client.invalidateQueries({ queryKey: ['org'] }), client.invalidateQueries({ queryKey: ['me'] })])
      avisar(t(done))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }
  const upload = (file: File | undefined) => {
    if (!file) return
    const form = new FormData()
    form.set('archivo', file)
    void send('/api/org/logo', { method: 'POST', body: form }, 'org.marca.logoGuardado')
  }

  return (
    <>
      <h2 className="seccion-titulo">{t('org.marca.titulo')}</h2>
      <form className="form forma-org" onSubmit={submit(() => void send('/api/org', { method: 'PATCH', body: { color: shown } }, 'org.marca.guardado'))}>
        <div className="campo">
          <label htmlFor="org-color">{t('org.marca.color')}</label>
          <input id="org-color" type="color" value={shown} onChange={(e) => setColor(e.target.value)} aria-describedby="org-color-razon" />
          <p id="org-color-razon" className="ayuda">
            {t('org.marca.razon', { razon: ratio.toFixed(2) })} {ratio < AA && t('org.marca.bajo')}
          </p>
        </div>
        <p className="vista-marca" style={{ background: shown, color: TEXTO_SOBRE_MARCA }}>
          {full.data.logo && <img src="/api/org/logo" alt="" />}
          {full.data.nombre}
        </p>
        <span className="acciones">
          <button type="submit" className="boton" disabled={color === null || ratio < AA}>
            {t('org.marca.guardar')}
          </button>
          {full.data.color && (
            <button type="button" className="boton-secundario" onClick={() => void send('/api/org', { method: 'PATCH', body: { color: '' } }, 'org.marca.guardado')}>
              {t('org.marca.restaurar')}
            </button>
          )}
        </span>
        <div className="campo">
          <label htmlFor="org-logo">{t('org.marca.logo')}</label>
          <FileInput id="org-logo" accept="image/png,image/jpeg" onChange={(e) => upload(e.target.files?.[0])} />
          <p className="ayuda">{t('org.marca.logoAyuda')}</p>
        </div>
        {full.data.logo && (
          <button type="button" className="boton-secundario" onClick={() => void send('/api/org/logo', { method: 'DELETE' }, 'org.marca.logoQuitado')}>
            {t('org.marca.quitarLogo')}
          </button>
        )}
      </form>
    </>
  )
}

function Locations({ admin }: { admin: boolean }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const locations = useLocations()
  const [place, setPlace] = useState({ nombre: '', direccion: '' })
  const [room, setRoom] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [adding, setAdding] = useState<number | null>(null)
  const [placeOpen, setPlaceOpen] = useState(false)
  const refresh = () => client.invalidateQueries({ queryKey: ['consultorios'] })
  const run = async (fn: () => Promise<unknown>, hecho = '') => {
    try {
      await fn()
      avisar(hecho)
      await refresh()
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <>
      <h2 className="seccion-titulo">{t('org.consultorios')}</h2>
      {locations.data?.length === 0 && <Empty>{t('org.sinConsultorios')}</Empty>}
      <div className="consultorios">
        {locations.data?.map((l) => {
          const open = admin && editing === l.id
          return (
            <section key={l.id} aria-labelledby={`consultorio-${l.id}`} className="consultorio">
              <div className="consultorio-cabecera">
                <h3 id={`consultorio-${l.id}`}>{l.nombre}</h3>
                {admin && (
                  <button
                    type="button"
                    className="boton-icono"
                    aria-label={t('org.editarConsultorio', { nombre: l.nombre })}
                    title={t('org.editarConsultorio', { nombre: l.nombre })}
                    aria-expanded={open}
                    onClick={() => {
                      setEditing(open ? null : l.id)
                      setAdding(null)
                    }}
                  >
                    <PencilIcon />
                  </button>
                )}
              </div>
              <ul className="lista-simple">
                {l.salas.map((s) => (
                  <li key={s.id}>
                    {s.nombre}
                    {open && (
                      <button type="button" className="boton-secundario" onClick={() => void run(() => api(`/api/org/salas/${s.id}`, { method: 'DELETE' }), t('mensajes.salaQuitada'))}>
                        {t('org.quitar')}
                        <span className="sr-only"> {s.nombre}</span>
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              {open && adding !== l.id && (
                <button type="button" className="boton-secundario" onClick={() => setAdding(l.id)}>
                  {t('org.nuevaSala')}
                </button>
              )}
              {open && adding === l.id && (
                <form
                  className="fila-agregar"
                  onSubmit={submit(
                    () =>
                      void run(async () => {
                        await api(`/api/org/consultorios/${l.id}/salas`, { method: 'POST', body: { nombre: room } })
                        setRoom('')
                        setAdding(null)
                      }, t('mensajes.salaAgregada')),
                  )}
                >
                  <div className="campo">
                    <label htmlFor={`sala-${l.id}`}>{t('org.salaNueva')}</label>
                    <input id={`sala-${l.id}`} required autoFocus value={room} onChange={(e) => setRoom(e.target.value)} />
                  </div>
                  <button type="submit" className="boton-secundario">
                    {t('org.agregarSala')}
                  </button>
                </form>
              )}
              {open && l.salas.length === 0 && (
                <button type="button" className="boton-secundario" onClick={() => void run(() => api(`/api/org/consultorios/${l.id}`, { method: 'DELETE' }), t('mensajes.consultorioQuitado'))}>
                  {t('org.quitarConsultorio')}
                </button>
              )}
            </section>
          )
        })}
      </div>
      {admin && !placeOpen && (
        <button type="button" className="boton-secundario" onClick={() => setPlaceOpen(true)}>
          {t('org.agregarConsultorio')}
        </button>
      )}
      {admin && placeOpen && (
        <form
          className="form rejilla-campos"
          onSubmit={submit(
            () =>
              void run(async () => {
                await api('/api/org/consultorios', { method: 'POST', body: place })
                setPlace({ nombre: '', direccion: '' })
                setPlaceOpen(false)
              }, t('mensajes.consultorioAgregado')),
          )}
        >
          <div className="campo">
            <label htmlFor="consultorio-nombre">{t('org.consultorioNombre')}</label>
            <input id="consultorio-nombre" required autoFocus value={place.nombre} onChange={(e) => setPlace({ ...place, nombre: e.target.value })} />
          </div>
          <div className="campo">
            <label htmlFor="consultorio-direccion">{t('org.direccion')}</label>
            <input id="consultorio-direccion" value={place.direccion} onChange={(e) => setPlace({ ...place, direccion: e.target.value })} />
          </div>
          <button type="submit" className="boton-secundario">
            {t('org.agregarConsultorio')}
          </button>
        </form>
      )}
    </>
  )
}

function Members({ admin }: { admin: boolean }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const org = useOrg()
  const members = useQuery({ queryKey: ['miembros'], queryFn: () => api<Member[]>('/api/org/miembros') })
  const [removing, setRemoving] = useState<number | null>(null)
  // ASVS B-18: quien perdió todos sus factores vuelve a inscribirse; se confirma como al quitar.
  const [resetting, setResetting] = useState<number | null>(null)
  const [invite, setInvite] = useState({ email: '', rol: 'terapeuta' })
  const [link, setLink] = useState<{ url: string; vence: string } | null>(null)
  const myId = keyring.current()?.userId

  const run = async (fn: () => Promise<unknown>, hecho = '') => {
    try {
      await fn()
      avisar(hecho)
      await client.invalidateQueries({ queryKey: ['miembros'] })
      await client.invalidateQueries({ queryKey: ['terapeutas'] })
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <>
      <h2 className="seccion-titulo">{t('org.miembros')}</h2>
      {members.data && (
        <table className="tabla">
          <thead>
            <tr>
              <th scope="col">{t('org.persona')}</th>
              <th scope="col">{t('org.correo')}</th>
              <th scope="col">{t('org.rol')}</th>
              {admin && <th scope="col">{t('org.acciones')}</th>}
            </tr>
          </thead>
          <tbody>
            {members.data.map((m) => (
              <tr key={m.id}>
                <td>
                  {m.nombre || '—'}
                  {m.usuario === myId && <span className="detalle"> ({t('org.tu')})</span>}
                </td>
                <td>{m.email}</td>
                <td>
                  {admin ? (
                    <select
                      aria-label={t('org.rolDe', { nombre: m.nombre || m.email })}
                      value={m.rol}
                      onChange={(e) => void run(() => api(`/api/org/miembros/${m.id}`, { method: 'PATCH', body: { rol: e.target.value } }), t('mensajes.cambiosGuardados'))}
                    >
                      {ROLES.map((r) => (
                        <option key={r} value={r}>
                          {t(`roles.${r}`)}
                        </option>
                      ))}
                    </select>
                  ) : (
                    t(`roles.${m.rol}`)
                  )}
                </td>
                {admin && (
                  <td>
                    {m.usuario === myId ? null : removing === m.id ? (
                      <span className="acciones">
                        <button
                          type="button"
                          className="boton-peligro"
                          onClick={() => void run(() => api(`/api/org/miembros/${m.id}`, { method: 'DELETE' }), t('mensajes.miembroQuitado')).then(() => setRemoving(null))}
                        >
                          {t('org.siQuitar')}
                        </button>
                        <button type="button" className="boton-secundario" onClick={() => setRemoving(null)}>
                          {t('app.cancelar')}
                        </button>
                      </span>
                    ) : resetting === m.id ? (
                      <span className="acciones">
                        <button
                          type="button"
                          className="boton-peligro"
                          onClick={() =>
                            void run(async () => {
                              await api(`/api/org/miembros/${m.id}/reiniciar-factores`, { method: 'POST' })
                              avisar(t('org.factoresReiniciados', { nombre: m.nombre || m.email }))
                            }).then(() => setResetting(null))
                          }
                        >
                          {t('org.siReiniciar')}
                        </button>
                        <button type="button" className="boton-secundario" onClick={() => setResetting(null)}>
                          {t('app.cancelar')}
                        </button>
                      </span>
                    ) : (
                      <span className="acciones">
                        <button
                          type="button"
                          className="boton-secundario"
                          onClick={() => void run(() => api(`/api/org/miembros/${m.id}/cerrar-sesiones`, { method: 'POST' }), t('mensajes.sesionesCerradas'))}
                        >
                          {t('org.cerrarSesiones')}
                          <span className="sr-only"> {m.nombre || m.email}</span>
                        </button>
                        <button type="button" className="boton-secundario" onClick={() => (setRemoving(null), setResetting(m.id))}>
                          {t('org.reiniciarFactores')}
                          <span className="sr-only"> {m.nombre || m.email}</span>
                        </button>
                        <button type="button" className="boton-secundario" onClick={() => (setResetting(null), setRemoving(m.id))}>
                          {t('org.quitarMiembro')}
                          <span className="sr-only"> {m.nombre || m.email}</span>
                        </button>
                      </span>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {removing !== null && <p role="alert">{t('org.quitarAviso')}</p>}
      {resetting !== null && <p role="alert">{t('org.reiniciarAviso')}</p>}
      {admin && (
        <>
          <h3 className="sub-titulo">{t('org.invitar')}</h3>
          <form
            className="form rejilla-campos"
            onSubmit={submit(
              () =>
                void run(async () => {
                  const out = await api<{ token: string; vence: string }>('/api/org/invitaciones', { method: 'POST', body: invite })
                  setLink({ url: `${window.location.origin}/invitacion/${out.token}`, vence: out.vence })
                  setInvite({ email: '', rol: invite.rol })
                }, t('mensajes.invitacionCreada')),
            )}
          >
            <div className="campo">
              <label htmlFor="invitar-correo">{t('org.correo')}</label>
              <input id="invitar-correo" type="email" required value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
            </div>
            <div className="campo">
              <label htmlFor="invitar-rol">{t('org.rol')}</label>
              <select id="invitar-rol" value={invite.rol} onChange={(e) => setInvite({ ...invite, rol: e.target.value })}>
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {t(`roles.${r}`)}
                  </option>
                ))}
              </select>
            </div>
            <button type="submit" className="boton-secundario">
              {t('org.crearInvitacion')}
            </button>
          </form>
          {link && (
            <div className="aviso-ical">
              <p>{t('org.invitacionTexto', { fecha: formatDateTime(link.vence, org.data?.zona_horaria) })}</p>
              <label htmlFor="invitacion-url">{t('org.invitacionEnlace')}</label>
              <input id="invitacion-url" readOnly value={link.url} onFocus={(e) => e.target.select()} />
            </div>
          )}
        </>
      )}
    </>
  )
}

function Fingerprints() {
  const { t } = useTranslation()
  const keys = useQuery({ queryKey: ['publicas'], queryFn: () => api<PublicKey[]>('/api/crypto/publicas') })
  const myId = keyring.current()?.userId
  const others = keys.data?.filter((k) => k.usuario !== myId) ?? []
  return (
    <>
      <h2 className="seccion-titulo">{t('org.huellas')}</h2>
      <p className="detalle">
        {t('org.huellasTexto')} <Link to="?ajustes=cuenta">{t('org.tuHuella')}</Link>
      </p>
      {keys.data && others.length === 0 && <Empty>{t('org.sinColegas')}</Empty>}
      <ul className="lista-simple huellas">
        {others.map((k) => (
          <li key={k.usuario}>
            <strong>{k.nombre || '—'}</strong>
            <code>{k.huella ?? t('org.sinHuella')}</code>
          </li>
        ))}
      </ul>
    </>
  )
}
