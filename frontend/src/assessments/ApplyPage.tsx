import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useParams, useSearchParams } from 'react-router'

import { api, ApiError } from '../api/client'
import { useLabel } from '../notes/label'
import { uploadAttachment } from '../records/attachments'
import { encryptResult, type ResultContent } from '../records/client'
import { FileTypeError } from '../records/filetype'
import { writeError } from '../records/pages/errors'
import { usePatientNames, useRecord } from '../records/useRecord'
import { FileInput, Notice, Skeleton } from '../ui/forms'
import { ApplyForm } from './ApplyForm'
import { RemoteLinks } from './RemoteLinks'
import { testsQuery, versionQuery, type TestOut } from './types'
import './assessments.css'
import { avisar, avisarError } from '../ui/avisos'

type Latest = { keyId: string; key: Uint8Array }

/** /expedientes/:uid/pruebas/aplicar?prueba=&cita=&modo=papel|linea[&accion=link|aplicar]: a donde
 * lleva el botón de una cita de prueba en Mi día (fase 8d). Con sala (papel) se sube el
 * escaneo y, si se quiere, las respuestas; sin sala, se manda el link o se aplica en la llamada. */
export function ApplyPage() {
  const { t } = useTranslation()
  const label = useLabel()
  const { uid = '' } = useParams()
  const [params] = useSearchParams()
  const paper = params.get('modo') === 'papel'
  const action = params.get('accion')
  const cita = params.get('cita') ?? undefined
  const { detail, latest } = useRecord(uid)
  const tests = useQuery(testsQuery)
  const test = tests.data?.find((x) => String(x.id) === params.get('prueba'))
  const names = usePatientNames(detail.data?.pacientes ?? [])
  const [done, setDone] = useState(false)

  if (detail.isPending || tests.isPending) return <Skeleton />
  if (!detail.data || !test) return <Notice kind="error">{t('paginas.noEncontrada.texto')}</Notice>

  return (
    <section aria-labelledby="titulo-aplicar">
      <div className="encabezado">
        <div>
          <p className="migas">
            <Link to="/">{t('nav.inicio')}</Link>
          </p>
          <h1 id="titulo-aplicar">{label(test.nombre)}</h1>
          <p className="detalle">{names.join(', ')}</p>
        </div>
      </div>
      {!latest && <Notice kind="error">{t('pruebas.sinLlave')}</Notice>}
      {done ? (
        <>
          <Notice>{t('pruebas.resultadoGuardado')}</Notice>
          <div className="acciones">
            <Link className="boton" to="/">
              {t('pruebas.volverInicio')}
            </Link>
            <Link className="boton-secundario" to={`/expedientes/${uid}`}>
              {t('pruebas.verExpediente')}
            </Link>
          </div>
        </>
      ) : (
        latest &&
        (paper ? (
          <PaperApply uid={uid} latest={latest} test={test} cita={cita} onDone={() => setDone(true)} />
        ) : (
          <>
            {action !== 'aplicar' && <RemoteLinks uid={uid} latest={latest} test={test} cita={cita} />}
            {action !== 'link' && <SessionApply uid={uid} latest={latest} test={test} cita={cita} onDone={() => setDone(true)} />}
          </>
        ))
      )}
    </section>
  )
}

/** Cifra el resultado con la llave vigente del expediente y lo guarda (una sola vez). */
async function saveResult(uid: string, latest: Latest, test: TestOut, content: ResultContent, extra: { cita?: string; adjunto?: string }) {
  const resultUid = crypto.randomUUID()
  const body = encryptResult(latest.key, latest.keyId, uid, resultUid, content, { testId: test.id, testVersion: test.version })
  await api(`/api/expedientes/${uid}/pruebas/${resultUid}`, { method: 'POST', body: { ...body, ...extra } })
}

/** Aplicar en sesión o en la videollamada. */
export function SessionApply({ uid, latest, test, cita, onDone }: { uid: string; latest: Latest; test: TestOut; cita?: string; onDone: () => void }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const definition = useQuery(versionQuery(test.id, test.version)).data
  if (!definition) return <Skeleton />
  const save = async (content: ResultContent) => {
    try {
      await saveResult(uid, latest, test, content, { cita })
    } catch (e) {
      throw new Error(writeError(e, t), { cause: e })
    }
    await client.invalidateQueries({ queryKey: ['resultados', uid] })
    avisar(t('mensajes.pruebaGuardada'))
    onDone()
  }
  return <ApplyForm definition={definition} onSubmit={save} level={2} />
}

/** En papel: el escaneo es obligatorio; las respuestas, opcionales (con ellas hay puntaje y gráfica). */
function PaperApply({ uid, latest, test, cita, onDone }: { uid: string; latest: Latest; test: TestOut; cita?: string; onDone: () => void }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const definition = useQuery(versionQuery(test.id, test.version)).data
  const [file, setFile] = useState<File | null>(null)
  const [withAnswers, setWithAnswers] = useState(false)
  const [busy, setBusy] = useState(false)

  const save = async (content: ResultContent) => {
    if (!file) throw new Error(t('pruebas.faltaArchivo'))
    setBusy(true)
    try {
      const adjunto = await uploadAttachment(latest, uid, file)
      await saveResult(uid, latest, test, content, { cita, adjunto })
    } catch (e) {
      const message =
        e instanceof FileTypeError ? t('expediente.adjuntos.tipoMalo') : e instanceof ApiError && e.status === 413 ? t('expediente.adjuntos.grande') : writeError(e, t)
      throw new Error(message, { cause: e })
    } finally {
      setBusy(false)
    }
    await client.invalidateQueries({ queryKey: ['resultados', uid] })
    await client.invalidateQueries({ queryKey: ['expediente', uid] })
    avisar(t('mensajes.pruebaGuardada'))
    onDone()
  }
  const fileOnly = async () => {
    try {
      await save({ respuestas: {}, puntajes: {}, alertas: [] })
    } catch (e) {
      avisarError(e instanceof Error ? e.message : t('app.error'))
    }
  }

  return (
    <div className="form">
      <div className="campo">
        <label htmlFor="escaneo">{t('pruebas.escaneo')}</label>
        <p className="ayuda" id="escaneo-ayuda">
          {t('pruebas.escaneoAyuda')}
        </p>
        <FileInput
          id="escaneo"
          accept="application/pdf,image/jpeg,image/png"
          aria-describedby="escaneo-ayuda"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </div>
      <Notice>{busy ? t('expediente.adjuntos.subiendo') : ''}</Notice>
      {withAnswers ? (
        definition ? (
          <ApplyForm definition={definition} onSubmit={save} onCancel={() => setWithAnswers(false)} level={2} />
        ) : (
          <Skeleton />
        )
      ) : (
        <>
          <div className="acciones">
            <Button className="boton" isDisabled={!file || busy} onPress={() => void fileOnly()}>
              {t('pruebas.guardarSoloArchivo')}
            </Button>
            <Button className="boton-secundario" onPress={() => setWithAnswers(true)}>
              {t('pruebas.capturarRespuestas')}
            </Button>
          </div>
        </>
      )}
    </div>
  )
}
