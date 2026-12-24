import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { api, ApiError } from '../../api/client'
import { useMe } from '../../app/session'
import { useLabel, type Text } from '../../notes/label'
import { formatDate } from '../../ui/format'
import { Empty, Field, FileInput, MenuSelect, Notice } from '../../ui/forms'
import { downloadAttachment, uploadAttachment } from '../attachments'
import { b64e } from '../../crypto/keys'
import { consentHash, decryptConsent, encryptConsent, fillConsent, openRemoteConsent, remoteKeypair, resultRecordKeyId } from '../client'
import { FileTypeError } from '../filetype'
import { usePatientNames, type RecordDetail } from '../useRecord'
import { writeError } from './errors'
import { Markdown } from './Markdown'
import { SectionPanel } from './SectionPanel'
import { SignaturePad } from './SignaturePad'
import { avisar, avisarError } from '../../ui/avisos'

const TIPOS = ['tratamiento', 'aviso_privacidad', 'uso_ia', 'grabacion'] as const

export interface ConsentOut {
  uid: string
  tipo: (typeof TIPOS)[number]
  metodo: 'sesion' | 'papel' | 'link'
  texto_sha256: string
  sobre: string
  adjunto: string | null
  firmado: string
  revocado: string | null
  ip: string | null
  user_agent: string
}

interface LinkOut {
  uid: string
  tipo: ConsentOut['tipo']
  caduca: string
}

const DAYS = [1, 3, 7, 14, 30]

interface TemplateItem {
  id: number
  nombre: Text
}

interface TemplateVersionOut {
  version_id: number
  definicion: { tipo: ConsentOut['tipo']; nombre: Text; texto: Text }
}

type Latest = { keyId: string; key: Uint8Array }

/** Pestaña Consentimientos (fase 9b): firmados en sesión, en papel o por link (9c),
 * inmutables, revocables una vez. Lo escrito antes con la sección genérica se sigue viendo
 * abajo, sin migrar. */
export function ConsentsPanel({ detail, keys, latest, canWrite }: { detail: RecordDetail; keys: Map<string, Uint8Array>; latest: Latest | null; canWrite: boolean }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const uid = detail.uid
  // staleTime 0: un paciente puede firmar por link en cualquier momento.
  const list = useQuery({ queryKey: ['consentimientos', uid], queryFn: () => api<ConsentOut[]>(`/api/expedientes/${uid}/consentimientos`), staleTime: 0 })
  const links = useQuery({
    queryKey: ['links-consentimientos', uid],
    queryFn: () => api<{ activa: boolean; links: LinkOut[] }>(`/api/expedientes/${uid}/consentimientos/links`),
    enabled: canWrite,
    staleTime: 0, // el paciente lo gasta en cualquier momento
  })
  const [adding, setAdding] = useState<'sesion' | 'papel' | 'link' | null>(null)
  const done = async () => {
    setAdding(null)
    await Promise.all([
      client.invalidateQueries({ queryKey: ['consentimientos', uid] }),
      client.invalidateQueries({ queryKey: ['links-consentimientos', uid] }),
      client.invalidateQueries({ queryKey: ['expediente', uid] }),
    ])
  }
  const legacy = detail.secciones.consentimientos

  return (
    <div className="panel">
      {canWrite && latest && adding === null && (
        <div className="acciones">
          <Button className="boton" onPress={() => setAdding('sesion')}>
            {t('expediente.consentimientos.enSesion')}
          </Button>
          <Button className="boton-secundario" onPress={() => setAdding('papel')}>
            {t('expediente.consentimientos.enPapel')}
          </Button>
          {links.data?.activa && (
            <Button className="boton-secundario" onPress={() => setAdding('link')}>
              {t('expediente.consentimientos.porLink')}
            </Button>
          )}
        </div>
      )}
      {adding === 'sesion' && latest && <SessionForm detail={detail} latest={latest} onDone={done} onCancel={() => setAdding(null)} />}
      {adding === 'papel' && latest && <PaperForm uid={uid} latest={latest} onDone={done} onCancel={() => setAdding(null)} />}
      {adding === 'link' && latest && <LinkForm uid={uid} latest={latest} onDone={done} onCancel={() => setAdding(null)} />}
      {links.data && links.data.links.length > 0 && <PendingLinks uid={uid} links={links.data.links} onChanged={done} />}
      {list.data?.length === 0 && <Empty>{t('expediente.consentimientos.ninguno')}</Empty>}
      <ul className="lista-simple">
        {list.data?.map((c) => (
          <ConsentItem key={c.uid} detail={detail} keys={keys} consent={c} canWrite={canWrite} onChanged={done} />
        ))}
      </ul>
      {legacy && (
        <section aria-labelledby="consentimientos-anteriores">
          <h2 id="consentimientos-anteriores">{t('expediente.consentimientos.anteriores')}</h2>
          <SectionPanel uid={uid} section="consentimientos" entry={legacy} keys={keys} latest={latest} canWrite={false} />
        </section>
      )}
    </div>
  )
}

function ConsentItem({ detail, keys, consent: c, canWrite, onChanged }: { detail: RecordDetail; keys: Map<string, Uint8Array>; consent: ConsentOut; canWrite: boolean; onChanged: () => Promise<void> }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const key = keys.get(resultRecordKeyId(c.sobre)) // por link, el key_id del sobre lleva el del expediente como prefijo
  const content = open && key ? (c.metodo === 'link' ? openRemoteConsent : decryptConsent)(key, detail.uid, c.uid, c.sobre) : null
  const scan = detail.adjuntos.find((a) => a.uid === c.adjunto)

  const revoke = async () => {
    try {
      await api(`/api/expedientes/${detail.uid}/consentimientos/${c.uid}/revocar`, { method: 'POST' })
      await onChanged()
      avisar(t('mensajes.consentimientoRevocado'))
    } catch (e) {
      avisarError(writeError(e, t))
    }
  }

  return (
    <li>
      <span>
        <strong>{t(`expediente.consentimientos.tipos.${c.tipo}`)}</strong>{' '}
        <span className="detalle">
          {t(`expediente.consentimientos.metodos.${c.metodo}`)} · {formatDate(c.firmado)} ·{' '}
          {c.revocado ? t('expediente.consentimientos.revocado', { fecha: formatDate(c.revocado) }) : t('expediente.consentimientos.vigente')}
        </span>
      </span>
      <Button className="boton-secundario" onPress={() => setOpen(!open)} aria-expanded={open}>
        {open ? t('expediente.consentimientos.ocultar') : t('expediente.consentimientos.ver')}
      </Button>
      {canWrite && !c.revocado && (
        <Button className="boton-secundario" onPress={() => void revoke()}>
          {t('expediente.consentimientos.revocar')}
        </Button>
      )}
      {content && (
        <div className="consentimiento">
          {content.texto !== undefined &&
            (consentHash(content.texto) === c.texto_sha256 ? (
              <Notice>{t('expediente.consentimientos.integro')}</Notice>
            ) : (
              <Notice kind="error">{t('expediente.consentimientos.alterado')}</Notice>
            ))}
          {content.texto && <Markdown source={content.texto} />}
          <p>{t('expediente.consentimientos.firmo', { nombre: content.nombre })}</p>
          {content.trazo && <img className="trazo" src={content.trazo} alt={t('expediente.consentimientos.trazoDe', { nombre: content.nombre })} />}
          {c.metodo === 'link' && <p className="detalle">{t('expediente.consentimientos.desde', { ip: c.ip ?? '', agente: c.user_agent })}</p>}
          {scan && (
            <Button className="boton-secundario" onPress={() => void downloadAttachment(keys, detail.uid, scan)}>
              {t('expediente.consentimientos.descargarEscaneo')}
            </Button>
          )}
        </div>
      )}
    </li>
  )
}

/** Las plantillas de consentimiento visibles y la última versión de la elegida. */
function useConsentTemplate() {
  const templates = useQuery({ queryKey: ['plantillas', 'consentimiento'], queryFn: () => api<TemplateItem[]>('/api/plantillas?tipo=consentimiento') })
  const [templateId, setTemplateId] = useState('')
  const version = useQuery({
    queryKey: ['plantilla', 'consentimiento', templateId],
    queryFn: () => api<TemplateVersionOut>(`/api/plantillas/${templateId}?tipo=consentimiento`),
    enabled: templateId !== '',
  })
  return { templates: templates.data, templateId, setTemplateId, version: version.data }
}

function TemplatePicker({ picked }: { picked: ReturnType<typeof useConsentTemplate> }) {
  const { t } = useTranslation()
  const label = useLabel()
  if (!picked.templates) return null // sin opciones todavía, el menú no abriría
  return (
    <MenuSelect
      label={t('expediente.consentimientos.plantilla')}
      value={picked.templateId}
      options={picked.templates.map((p) => ({ id: String(p.id), label: label(p.nombre) }))}
      onChange={picked.setTemplateId}
      isRequired
    />
  )
}

function SessionForm({ detail, latest, onDone, onCancel }: { detail: RecordDetail; latest: Latest; onDone: () => Promise<void>; onCancel: () => void }) {
  const { t } = useTranslation()
  const label = useLabel()
  const me = useMe().data
  const names = usePatientNames(detail.pacientes)
  const picked = useConsentTemplate()
  const version = picked.version
  const [patient, setPatient] = useState('')
  const [name, setName] = useState('')
  const [trazo, setTrazo] = useState<string | null>(null)
  const paciente = patient || names[0] || ''
  const def = version?.definicion
  const texto = def ? fillConsent(label(def.texto), { paciente, profesionista: me?.nombre ?? '', cedula: me?.cedula ?? '' }) : ''

  const save = async () => {
    if (!def || !version) return
    const consentUid = crypto.randomUUID()
    try {
      await api(`/api/expedientes/${detail.uid}/consentimientos/${consentUid}`, {
        method: 'POST',
        body: {
          ...encryptConsent(latest.key, latest.keyId, detail.uid, consentUid, { texto, nombre: name.trim(), trazo }),
          tipo: def.tipo,
          plantilla_version: version.version_id,
          texto_sha256: consentHash(texto),
        },
      })
      await onDone()
      avisar(t('mensajes.consentimientoGuardado'))
    } catch (e) {
      avisarError(writeError(e, t))
    }
  }

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void save())}>
      <TemplatePicker picked={picked} />
      {names.length > 1 && (
        <MenuSelect label={t('expediente.consentimientos.paciente')} value={paciente} options={names.map((n) => ({ id: n, label: n }))} onChange={setPatient} isRequired />
      )}
      {/* La plantilla pone la cédula de quien atiende: si falta, el documento firmado saldría con el hueco. */}
      {me && !me.cedula && (
        <p className="aviso" role="note">
          {t('expediente.consentimientos.sinCedula')} <Link to="?ajustes=cuenta">{t('expediente.consentimientos.irCuenta')}</Link>
        </p>
      )}
      {texto && (
        <div className="consentimiento" aria-live="polite">
          <Markdown source={texto} />
        </div>
      )}
      <Field label={t('expediente.consentimientos.nombre')} value={name} onChange={setName} isRequired />
      <SignaturePad onChange={setTrazo} />
      <div className="acciones">
        <Button type="submit" className="boton" isDisabled={!def || !name.trim()}>
          {t('expediente.consentimientos.aceptar')}
        </Button>
        <Button className="boton-secundario" onPress={onCancel}>
          {t('expediente.cancelar')}
        </Button>
      </div>
    </Form>
  )
}

function PaperForm({ uid, latest, onDone, onCancel }: { uid: string; latest: Latest; onDone: () => Promise<void>; onCancel: () => void }) {
  const { t } = useTranslation()
  const [tipo, setTipo] = useState('')
  const [name, setName] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)

  const save = async () => {
    if (!file || !tipo) return
    setBusy(true)
    const consentUid = crypto.randomUUID()
    try {
      const adjunto = await uploadAttachment(latest, uid, file)
      await api(`/api/expedientes/${uid}/consentimientos/${consentUid}`, {
        method: 'POST',
        body: { ...encryptConsent(latest.key, latest.keyId, uid, consentUid, { nombre: name.trim() }), tipo, adjunto },
      })
      await onDone()
      avisar(t('mensajes.consentimientoGuardado'))
    } catch (e) {
      avisarError(e instanceof FileTypeError ? t('expediente.adjuntos.tipoMalo') : e instanceof ApiError && e.status === 413 ? t('expediente.adjuntos.grande') : writeError(e, t))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void save())}>
      <MenuSelect
        label={t('expediente.consentimientos.tipo')}
        value={tipo}
        options={TIPOS.map((id) => ({ id, label: t(`expediente.consentimientos.tipos.${id}`) }))}
        onChange={setTipo}
        isRequired
      />
      <Field label={t('expediente.consentimientos.nombre')} value={name} onChange={setName} isRequired />
      <div className="campo">
        <label htmlFor="consentimiento-escaneo">{t('expediente.consentimientos.escaneo')}</label>
        <FileInput id="consentimiento-escaneo" accept="application/pdf,image/jpeg,image/png" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </div>
      <Notice>{busy ? t('expediente.adjuntos.subiendo') : ''}</Notice>
      <div className="acciones">
        <Button type="submit" className="boton" isDisabled={busy || !file || !tipo || !name.trim()}>
          {t('expediente.consentimientos.guardarPapel')}
        </Button>
        <Button className="boton-secundario" onPress={onCancel}>
          {t('expediente.cancelar')}
        </Button>
      </div>
    </Form>
  )
}

/** Por link de un solo uso (fase 9c): el par X25519 del link sale de la llave del expediente y aquí
 * solo se manda la pública. El link se muestra una sola vez. */
function LinkForm({ uid, latest, onDone, onCancel }: { uid: string; latest: Latest; onDone: () => Promise<void>; onCancel: () => void }) {
  const { t } = useTranslation()
  const picked = useConsentTemplate()
  const [days, setDays] = useState(7)
  const [created, setCreated] = useState({ url: '', solo_red_local: false })

  const create = async () => {
    if (!picked.version) return
    const linkUid = crypto.randomUUID()
    const { publicKey } = remoteKeypair(latest.key, linkUid)
    const body = { uid: linkUid, plantilla_version: picked.version.version_id, key_id: latest.keyId, llave_publica: b64e(publicKey), dias: days }
    try {
      setCreated(await api<typeof created>(`/api/expedientes/${uid}/consentimientos/links`, { method: 'POST', body }))
      avisar(t('mensajes.enlaceCreado'))
    } catch (e) {
      avisarError(writeError(e, t))
    }
  }

  if (created.url) {
    return (
      <div className="aviso-ical">
        <p>{t('pruebas.linkUnaVez')}</p>
        <label htmlFor="consentimiento-link">{t('pruebas.link')}</label>
        <input id="consentimiento-link" readOnly value={created.url} onFocus={(e) => e.target.select()} />
        <button type="button" className="boton-secundario" onClick={() => void navigator.clipboard?.writeText(created.url).then(() => avisar(t('pruebas.copiado')))}>
          {t('pruebas.copiar')}
        </button>
        <Notice>{created.solo_red_local ? t('pruebas.soloRedLocal') : ''}</Notice>
        <Button className="boton-secundario" onPress={() => void onDone()}>
          {t('expediente.consentimientos.listo')}
        </Button>
      </div>
    )
  }

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void create())}>
      <TemplatePicker picked={picked} />
      <div className="campo">
        <label htmlFor="consentimiento-caducidad">{t('pruebas.caducidad')}</label>
        <select id="consentimiento-caducidad" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {DAYS.map((d) => (
            <option key={d} value={d}>
              {t('pruebas.dias', { count: d })}
            </option>
          ))}
        </select>
      </div>
      <div className="acciones">
        <Button type="submit" className="boton" isDisabled={!picked.version}>
          {t('expediente.consentimientos.crearLink')}
        </Button>
        <Button className="boton-secundario" onPress={onCancel}>
          {t('expediente.cancelar')}
        </Button>
      </div>
    </Form>
  )
}

function PendingLinks({ uid, links, onChanged }: { uid: string; links: LinkOut[]; onChanged: () => Promise<void> }) {
  const { t } = useTranslation()
  const revoke = async (link: string) => {
    try {
      await api(`/api/expedientes/${uid}/consentimientos/links/${link}`, { method: 'DELETE' })
      avisar(t('mensajes.enlaceRevocado'))
    } catch (e) {
      avisarError(writeError(e, t))
    }
    await onChanged()
  }
  return (
    <section aria-labelledby="consentimientos-links">
      <h2 id="consentimientos-links">{t('pruebas.linksPendientes')}</h2>
      <ul className="lista-simple">
        {links.map((l) => {
          const tipo = t(`expediente.consentimientos.tipos.${l.tipo}`)
          return (
            <li key={l.uid}>
              <span>
                <strong>{tipo}</strong>
                <span className="detalle"> · {t('pruebas.caduca', { fecha: formatDate(l.caduca) })}</span>
              </span>
              <Button className="boton-secundario" aria-label={t('pruebas.revocarDe', { prueba: tipo })} onPress={() => void revoke(l.uid)}>
                {t('pruebas.revocar')}
              </Button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
