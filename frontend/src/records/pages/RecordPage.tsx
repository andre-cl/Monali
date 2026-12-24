import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Tab, TabList, TabPanel, Tabs, type Key } from 'react-aria-components'
import { Trans, useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useParams } from 'react-router'

import { IaPanel } from '../../ai/IaPanel'
import { BackIcon } from '../../app/icons'
import { useIaEstado } from '../../ai/useIaEstado'
import { api } from '../../api/client'
import { AssessmentsPanel } from '../../assessments/AssessmentsPanel'
import { useMe, useSolo } from '../../app/session'
import { keyring } from '../../crypto/keyring'
import { randomKey } from '../../crypto/keys'
import { formatDate } from '../../ui/format'
import { LoadError, Notice, Skeleton } from '../../ui/forms'
import { PdfButtons } from '../../pdf/PdfButtons'
import { useReadOnly } from '../../ui/readOnly'
import '../../ui/ui.css'
import { newRecord } from '../client'
import { usePatientLinks, useRecord } from '../useRecord'
import { AccessPanel } from './AccessPanel'
import { AttachmentsPanel } from './AttachmentsPanel'
import { ConsentsPanel } from './ConsentsPanel'
import { writeError } from './errors'
import { NotesPanel } from './NotesPanel'
import { SectionPanel } from './SectionPanel'
import { SummaryPanel } from './SummaryPanel'
import { TasksPanel } from './TasksPanel'
import './record.css'
import { avisar, avisarError } from '../../ui/avisos'

// Consentimientos tiene su propio panel (fase 9b); la sección genérica vieja se ve dentro, solo lectura.
const SECTIONS = ['historia', 'diagnosticos', 'medicacion', 'contactos_emergencia', 'siguiente_sesion']
const TABS_SESION = ['notas', 'pruebas', 'siguiente_sesion', 'tareas', 'adjuntos']
const TABS_FICHA = ['historia', 'diagnosticos', 'medicacion', 'consentimientos', 'contactos_emergencia']

export function RecordPage() {
  const { t } = useTranslation()
  const { uid = '' } = useParams()
  const readOnly = useReadOnly()
  const client = useQueryClient()
  const { detail, keys, issue, latest } = useRecord(uid)
  const role = useMe().data?.rol
  const solo = useSolo()
  const names = usePatientLinks(detail.data?.pacientes ?? [])
  const ia = useIaEstado()
  const [tab, setTab] = useState<Key>('resumen')
  const navigate = useNavigate()
  const location = useLocation()
  // 'default' = se abrió la URL directo: no hay a dónde regresar en la app.
  const back = () => (location.key !== 'default' ? navigate(-1) : navigate('/pacientes'))

  if (detail.isPending) return <Skeleton />
  if (detail.isError) return <LoadError error={detail.error} onRetry={() => void detail.refetch()} />
  const d = detail.data
  const canWrite = !readOnly && !d.rotacion_pendiente && latest !== null
  const manager = d.acceso !== null

  const rotate = async () => {
    const me = keyring.current()
    if (!me) return
    try {
      const org = await api<{ propiedad: string }>('/api/org')
      const body = newRecord(randomKey(), { [me.userId]: me.publicKey }, {
        signerPrivate: me.privateKey,
        recordUid: uid,
        version: d.version_llave + 1,
        orgKey: org.propiedad === 'clinic' ? keyring.orgKey() : null,
      })
      await api(`/api/expedientes/${uid}/llave`, { method: 'POST', body: { copia_org: body.copia_org, entregas: body.entregas, firmas: body.firmas } })
      avisar(t('mensajes.llaveRenovada'))
    } catch (e) {
      avisarError(writeError(e, t))
    } finally {
      await client.invalidateQueries({ queryKey: ['expediente', uid] })
    }
  }

  return (
    <div className="con-contexto">
      <section className="trabajo" aria-labelledby="titulo">
        <div className="encabezado">
          <div>
            <Button className="volver-texto" onPress={back}>
              <BackIcon />
              {t('expediente.volver')}
            </Button>
            <h1 id="titulo">
              {names.length ? (
                <Trans
                  i18nKey="expediente.de"
                  components={{
                    nombres: (
                      <>
                        {names.map((n, i) => (
                          <span key={n.id}>
                            {i > 0 && ' · '}
                            <Link to={`/pacientes/${n.id}`}>{n.nombre}</Link>
                          </span>
                        ))}
                      </>
                    ),
                  }}
                />
              ) : (
                t('expediente.titulo')
              )}
            </h1>
          </div>
          <div>
            <p className="migas">{t('expediente.creado', { fecha: formatDate(d.creado) })}</p>
            <PdfButtons detail={d} keys={keys} tipos={['expediente', 'resumen']} />
          </div>
        </div>
        {issue && <Notice kind="error">{t('expediente.sinLlave', { motivo: t(`confianza.${issue}`) })}</Notice>}
        {d.rotacion_pendiente && (
          <div className="aviso-error" role="alert">
            <p>{t('expediente.rotacion')}</p>
            {manager && !readOnly && (
              <>
                <p>{t('expediente.rotarTexto')}</p>
                <Button className="boton" onPress={() => void rotate()}>
                  {t('expediente.rotar')}
                </Button>
              </>
            )}
          </div>
        )}
        <Tabs className="pestanas" selectedKey={tab} onSelectionChange={setTab}>
          <TabList aria-label={t('expediente.titulo')}>
            {/* Dos grupos por uso: lo de cada sesión primero; la ficha clínica, aparte. */}
            {['resumen', ...TABS_SESION, ...(ia ? ['ia'] : []), ...TABS_FICHA].map((id) => (
              <Tab key={id} id={id} className={TABS_FICHA.includes(id) ? 'grupo-ficha' : undefined}>
                {t(`expediente.pestanas.${id}`)}
              </Tab>
            ))}
          </TabList>
          <TabPanel id="resumen">
            <SummaryPanel detail={d} keys={keys} canWrite={canWrite && role !== 'supervisor'} onOpen={setTab} />
          </TabPanel>
          <TabPanel id="notas">
            <NotesPanel uid={uid} keys={keys} canWrite={canWrite && role !== 'supervisor'} />
          </TabPanel>
          {SECTIONS.map((s) => (
            <TabPanel key={s} id={s}>
              <SectionPanel uid={uid} section={s} entry={d.secciones[s]} keys={keys} latest={latest} canWrite={canWrite} />
            </TabPanel>
          ))}
          <TabPanel id="pruebas">
            <AssessmentsPanel uid={uid} keys={keys} adjuntos={d.adjuntos} canWrite={!readOnly && role !== 'supervisor'} />
          </TabPanel>
          <TabPanel id="tareas">
            <TasksPanel uid={uid} keys={keys} latest={latest} canWrite={canWrite} />
          </TabPanel>
          <TabPanel id="consentimientos">
            <ConsentsPanel detail={d} keys={keys} latest={latest} canWrite={canWrite} />
          </TabPanel>
          {ia && (
            <TabPanel id="ia">
              <IaPanel detail={d} keys={keys} estado={ia} latest={canWrite && role !== 'supervisor' ? latest : null} />
            </TabPanel>
          )}
          <TabPanel id="adjuntos">
            <AttachmentsPanel detail={d} keys={keys} latest={latest} canWrite={canWrite} />
          </TabPanel>
        </Tabs>
      </section>
      {!solo && (
        <aside className="contexto" aria-labelledby="acceso">
          <h2 id="acceso">{t('expediente.acceso')}</h2>
          <AccessPanel detail={d} latest={readOnly ? null : latest} />
        </aside>
      )}
    </div>
  )
}
