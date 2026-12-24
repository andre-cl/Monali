import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../../api/client'
import { formatDateTime } from '../../ui/format'
import { Empty, Field, MenuSelect, Notice } from '../../ui/forms'
import { decryptSection, encryptSection } from '../client'
import { keyOf, type SectionEntry } from '../useRecord'
import { writeError } from './errors'
import { Markdown } from './Markdown'
import { avisar, avisarError } from '../../ui/avisos'

type Content = Record<string, unknown>
type CieVersion = 'cie11' | 'cie10'
interface Diagnosis {
  codigo: string
  descripcion: string
  // La licencia de la CIE-11 pide guardar la URI con la clave; los viejos no la traen.
  version?: CieVersion
  uri?: string
}
type CieCode = { clave: string; descripcion: string; uri: string }
const searchCie = (version: CieVersion, q: string) => api<CieCode[]>(`/api/catalogos/cie?version=${version}&q=${encodeURIComponent(q)}`)

function View({ section, data }: { section: string; data: Content }) {
  const { t } = useTranslation()
  if (section === 'diagnosticos') {
    const list = (data.diagnosticos as Diagnosis[] | undefined) ?? []
    return (
      <>
        {list.length === 0 ? (
          <Empty>{t('expediente.sinDiagnosticos')}</Empty>
        ) : (
          <ul className="lista-simple">
            {list.map((d) => (
              <li key={d.codigo}>
                <span>
                  <strong>{d.codigo}</strong> {d.descripcion}
                </span>
              </li>
            ))}
          </ul>
        )}
        {typeof data.texto === 'string' && data.texto && <Markdown source={data.texto} />}
      </>
    )
  }
  if (typeof data.texto === 'string') return <Markdown source={data.texto} />
  // Lo escrito con otra forma (seed, consentimientos): cada campo con su nombre.
  return (
    <dl className="ficha">
      {Object.entries(data).map(([k, v]) => (
        <div key={k} style={{ display: 'contents' }}>
          <dt>{k}</dt>
          <dd>{typeof v === 'string' ? v : JSON.stringify(v)}</dd>
        </div>
      ))}
    </dl>
  )
}

function Editor({ section, initial, onSave, onCancel }: { section: string; initial: Content; onSave: (c: Content) => Promise<void>; onCancel: () => void }) {
  const { t } = useTranslation()
  const [text, setText] = useState(typeof initial.texto === 'string' ? initial.texto : '')
  const [diagnoses, setDiagnoses] = useState<Diagnosis[]>((initial.diagnosticos as Diagnosis[] | undefined) ?? [])
  const [consent, setConsent] = useState({
    aviso_version: String(initial.aviso_version ?? ''),
    firma: String(initial.firma ?? ''),
  })
  const [search, setSearch] = useState('')
  const [version, setVersion] = useState<CieVersion>('cie11')
  const cie = useQuery({
    queryKey: ['cie', version, search],
    queryFn: () => searchCie(version, search),
    enabled: section === 'diagnosticos' && search.trim().length >= 2,
  })
  // Sin búsqueda: ¿esta versión tiene claves? La CIE-10 hay que importarla (docs/user/diagnosticos-cie.md).
  const catalog = useQuery({
    queryKey: ['cie', version, ''],
    queryFn: () => searchCie(version, ''),
    enabled: section === 'diagnosticos',
    staleTime: Infinity,
  })
  const save = () =>
    onSave(
      section === 'consentimientos'
        ? { ...consent, fecha: new Date().toISOString() }
        : section === 'diagnosticos'
          ? { diagnosticos: diagnoses, texto: text }
          : { texto: text },
    )

  const texto = (
    <div className="campo">
      <label htmlFor={`texto-${section}`}>{t('expediente.texto')}</label>
      <textarea id={`texto-${section}`} rows={10} value={text} onChange={(e) => setText(e.target.value)} />
    </div>
  )

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void save())}>
      {section === 'consentimientos' ? (
        <>
          <Field label={t('expediente.aviso')} value={consent.aviso_version} onChange={(v) => setConsent({ ...consent, aviso_version: v })} isRequired />
          <Field label={t('expediente.firma')} value={consent.firma} onChange={(v) => setConsent({ ...consent, firma: v })} isRequired />
        </>
      ) : (
        <>
          {section === 'diagnosticos' ? (
            <div className="diagnosticos-editor">
              {/* tabIndex: la región tiene scroll propio y debe poder desplazarse con teclado (axe). */}
              <section className="diagnosticos-agregados" aria-labelledby={`agregados-${section}`} tabIndex={0}>
                <h2 id={`agregados-${section}`}>{t('expediente.diagnosticosAgregados')}</h2>
                {diagnoses.length === 0 ? (
                  <Empty>{t('expediente.sinDiagnosticos')}</Empty>
                ) : (
                  <ul className="lista-simple">
                    {diagnoses.map((d) => (
                      <li key={d.codigo}>
                        <span>
                          <strong>{d.codigo}</strong> {d.descripcion}
                        </span>
                        <Button className="boton-secundario" onPress={() => setDiagnoses(diagnoses.filter((x) => x.codigo !== d.codigo))}>
                          {t('expediente.quitar')}
                        </Button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              <div className="form">
                <MenuSelect
                  label={t('expediente.cieCatalogo')}
                  value={version}
                  options={[
                    { id: 'cie11', label: t('expediente.cie11') },
                    { id: 'cie10', label: t('expediente.cie10') },
                  ]}
                  onChange={(v) => setVersion(v as CieVersion)}
                />
                {catalog.data?.length === 0 && <Notice>{t('expediente.cieSinImportar', { version: t(`expediente.${version}`) })}</Notice>}
                <Field label={t('expediente.cie')} type="search" value={search} onChange={setSearch} autoComplete="off" />
                <ul className="lista-simple" aria-live="polite">
                  {cie.data?.slice(0, 8).map((c) => (
                    <li key={c.clave}>
                      <span>
                        <strong>{c.clave}</strong> {c.descripcion}
                      </span>
                      <Button
                        className="boton-secundario"
                        isDisabled={diagnoses.some((d) => d.codigo === c.clave)}
                        onPress={() => setDiagnoses([...diagnoses, { codigo: c.clave, descripcion: c.descripcion, version, ...(c.uri && { uri: c.uri }) }])}
                      >
                        {t('expediente.agregar')}
                      </Button>
                    </li>
                  ))}
                </ul>
                {version === 'cie11' && (
                  <p className="detalle">
                    {/* La licencia de la OMS pide citarla donde se use la CIE-11. */}
                    <a href="https://icd.who.int/browse11" target="_blank" rel="noreferrer">
                      {t('expediente.cieCita')}
                    </a>
                  </p>
                )}
                {texto}
              </div>
            </div>
          ) : (
            texto
          )}
        </>
      )}
      <div className="acciones">
        <Button type="submit" className="boton">
          {t('expediente.guardar')}
        </Button>
        <Button className="boton-secundario" onPress={onCancel}>
          {t('expediente.cancelar')}
        </Button>
      </div>
    </Form>
  )
}

/** Una sección: la versión vigente, editar = versión nueva (solo inserción), y su historial. */
export function SectionPanel({
  uid,
  section,
  entry,
  keys,
  latest,
  canWrite,
}: {
  uid: string
  section: string
  entry?: SectionEntry
  keys: Map<string, Uint8Array>
  latest: { keyId: string; key: Uint8Array } | null
  canWrite: boolean
}) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [showHistory, setShowHistory] = useState(false)
  const open = (e: SectionEntry): Content | null => {
    const key = keyOf(keys, e.sobre)
    return key ? decryptSection<Content>(key, uid, section, e.version, e.sobre) : null
  }
  const current = entry ? open(entry) : null
  const history = useQuery({
    queryKey: ['historial', uid, section],
    queryFn: () => api<SectionEntry[]>(`/api/expedientes/${uid}/secciones/${section}`),
    enabled: showHistory,
  })

  const save = async (content: Content) => {
    if (!latest) return
    try {
      const body = encryptSection(latest.key, latest.keyId, uid, section, (entry?.version ?? 0) + 1, content)
      await api(`/api/expedientes/${uid}/secciones/${section}`, { method: 'POST', body })
      setEditing(false)
      avisar(t('mensajes.cambiosGuardados'))
    } catch (e) {
      avisarError(writeError(e, t))
    } finally {
      await client.invalidateQueries({ queryKey: ['expediente', uid] })
      await client.invalidateQueries({ queryKey: ['historial', uid, section] })
    }
  }

  return (
    <div className="panel">
      {editing ? (
        <Editor section={section} initial={current ?? {}} onSave={save} onCancel={() => setEditing(false)} />
      ) : (
        <>
          {entry && current ? (
            <>
              <p className="detalle">{t('expediente.version', { n: entry.version, fecha: formatDateTime(entry.fecha) })}</p>
              <View section={section} data={current} />
            </>
          ) : (
            <Empty>{t('expediente.vacio')}</Empty>
          )}
          {canWrite && latest && (
            <Button className="boton-secundario" onPress={() => setEditing(true)}>
              {t('expediente.editar')}
            </Button>
          )}
        </>
      )}
      {entry && entry.version > 1 && (
        <details className="historial" onToggle={(e) => setShowHistory((e.target as HTMLDetailsElement).open)}>
          <summary>{t('expediente.historial')}</summary>
          {history.data
            ?.filter((h) => h.version < entry.version)
            .reverse()
            .map((h) => {
              const data = open(h)
              return (
                <article key={h.version}>
                  <p className="detalle">{t('expediente.version', { n: h.version, fecha: formatDateTime(h.fecha) })}</p>
                  {data && <View section={section} data={data} />}
                </article>
              )
            })}
        </details>
      )}
    </div>
  )
}
