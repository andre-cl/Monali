import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Button, Checkbox } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '../api/client'
import { useLabel } from '../notes/label'
import { audioFile } from '../records/filetype'
import { FileInput, Notice } from '../ui/forms'
import { transcribir, type TranscripcionEstado } from './transcribir'
import { avisarError, mensajeError } from '../ui/avisos'

interface Plantilla {
  id: number
  nombre: string | Record<string, string>
  predeterminada: boolean
}

type Props = {
  uid: string
  busy: boolean
  // `audio`: el de la sesión si el interruptor está encendido (fase 13f); null = descartado.
  onResumir: (transcripcion: string, plantilla: number, audio: File | null) => void
  onGuardar: (transcripcion: string, plantilla: number, audio: File | null) => void
}

const minutos = (s: number) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`

/**
 * Grabar o subir el audio de una sesión y transcribirlo (fase 13e). Sin consentimiento de
 * grabación vigente el servidor responde 403 y aquí no aparece ni el grabador ni el campo de archivo.
 * El audio solo vive en memoria y se descarta al transcribir o al cancelar, salvo que el terapeuta
 * encienda «Guardar el audio» (fase 13f): entonces va cifrado como adjunto del borrador.
 */
export function Transcripcion({ uid, busy, onResumir, onGuardar }: Props) {
  const { t } = useTranslation()
  const label = useLabel()
  const client = useQueryClient()
  const estado = useQuery({
    queryKey: ['ia', 'transcripcion', uid],
    queryFn: () => api<TranscripcionEstado>(`/api/ia/expedientes/${uid}/transcripcion`),
    retry: false,
  })
  const plantillas = useQuery({ queryKey: ['plantillas'], queryFn: () => api<Plantilla[]>('/api/plantillas') })
  const [audio, setAudio] = useState<Blob | null>(null)
  const [grabando, setGrabando] = useState(false)
  const [segundos, setSegundos] = useState(0)
  const [nube, setNube] = useState(false)
  const [texto, setTexto] = useState('')
  const [elegida, setElegida] = useState<number | null>(null)
  const [enviando, setEnviando] = useState(false)
  const [guardado, setGuardado] = useState<File | null>(null)
  const [noSeGuarda, setNoSeGuarda] = useState(false)
  const recorder = useRef<MediaRecorder | null>(null)

  useEffect(() => {
    if (!grabando) return
    const id = setInterval(() => setSegundos((s) => s + 1), 1000)
    return () => clearInterval(id)
  }, [grabando])
  // Al salir de la pestaña se suelta el micrófono.
  useEffect(() => () => recorder.current?.stream.getTracks().forEach((track) => track.stop()), [])

  if (estado.isPending) return null
  if (estado.error) {
    const e = estado.error
    return <Notice kind="error">{mensajeError(e, t)}</Notice>
  }
  const info = estado.data
  const plantilla = elegida ?? plantillas.data?.find((p) => p.predeterminada)?.id ?? plantillas.data?.[0]?.id

  const grabar = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const rec = new MediaRecorder(stream)
      const partes: Blob[] = []
      rec.ondataavailable = (e) => partes.push(e.data)
      rec.onstop = () => {
        stream.getTracks().forEach((track) => track.stop())
        setAudio(new Blob(partes, { type: rec.mimeType || 'audio/webm' }))
        setGrabando(false)
      }
      recorder.current = rec
      rec.start()
      setSegundos(0)
      setGrabando(true)
    } catch {
      avisarError(t('ia.transcripcion.sinMicrofono'))
    }
  }

  const enviar = async (a: Blob) => {
    setEnviando(true)
    try {
      setTexto(await transcribir(uid, info, a))
      const conservar = info.guardar_audio ? await audioFile(a) : null
      setGuardado(conservar)
      setNoSeGuarda(info.guardar_audio && !conservar)
      setAudio(null) // sin el interruptor, descartado: solo vivió en memoria
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError && e.detail ? e.detail : t('ia.transcripcion.error'))
    } finally {
      setEnviando(false)
    }
  }

  const descartar = () => {
    setAudio(null)
    setGuardado(null)
    setNoSeGuarda(false)
    setTexto('')
    setNube(false)
  }

  const cambiarGuardar = async (guardar: boolean) => {
    try {
      await api('/api/ia/mi-audio', { method: 'PUT', body: { guardar } })
      client.setQueryData(['ia', 'transcripcion', uid], { ...info, guardar_audio: guardar })
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <section aria-labelledby="ia-transcripcion" className="ia-transcripcion">
      <h2 id="ia-transcripcion">{t('ia.transcripcion.sesion')}</h2>
      <p>{t(info.guardar_audio ? 'ia.transcripcion.introGuardar' : 'ia.transcripcion.intro')}</p>
      {!texto && (
        <Checkbox className="casilla" isSelected={info.guardar_audio} isDisabled={enviando} onChange={(v) => void cambiarGuardar(v)}>
          <span className="caja" aria-hidden="true">
            <svg viewBox="0 0 18 18">
              <polyline points="3 9.5 7.5 14 15 4.5" />
            </svg>
          </span>
          {t('ia.transcripcion.guardarAudio')}
        </Checkbox>
      )}
      {!audio && !texto && (
        <div className="acciones">
          {grabando ? (
            <>
              <p className="grabando" role="status">
                <span aria-hidden="true">● </span>
                {t('ia.transcripcion.grabando', { tiempo: minutos(segundos) })}
              </p>
              <Button className="boton" onPress={() => recorder.current?.stop()}>
                {t('ia.transcripcion.detener')}
              </Button>
            </>
          ) : (
            <>
              <Button className="boton-secundario" onPress={() => void grabar()}>
                {t('ia.transcripcion.grabar')}
              </Button>
              <div className="campo">
                <label htmlFor="ia-audio">{t('ia.transcripcion.subir')}</label>
                <FileInput
                  id="ia-audio"
                  accept="audio/*"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    e.target.value = ''
                    if (file) setAudio(file)
                  }}
                />
              </div>
            </>
          )}
        </div>
      )}
      {audio && (
        <div className="form">
          <p>{t('ia.transcripcion.listo', { mb: (audio.size / 1024 / 1024).toFixed(1) })}</p>
          {!info.local && (
            <Checkbox className="casilla" isSelected={nube} onChange={setNube}>
              <span className="caja" aria-hidden="true">
                <svg viewBox="0 0 18 18">
                  <polyline points="3 9.5 7.5 14 15 4.5" />
                </svg>
              </span>
              {t('ia.transcripcion.aceptoNube')}
            </Checkbox>
          )}
          <div className="acciones">
            <Button className="boton" isDisabled={enviando || (!info.local && !nube)} onPress={() => void enviar(audio)}>
              {t('ia.transcripcion.transcribir')}
            </Button>
            <Button className="boton-secundario" isDisabled={enviando} onPress={descartar}>
              {t('ia.transcripcion.descartar')}
            </Button>
          </div>
        </div>
      )}
      <Notice>{enviando ? t('ia.transcripcion.trabajando') : ''}</Notice>
      <Notice>{noSeGuarda ? t('ia.transcripcion.audioNoSeGuarda') : ''}</Notice>
      {texto && (
        <div className="form">
          <h3>{t('nota.transcripcion')}</h3>
          <pre className="ia-texto" tabIndex={0}>
            {texto}
          </pre>
          <div className="campo">
            <label htmlFor="ia-plantilla">{t('ia.transcripcion.plantilla')}</label>
            <select id="ia-plantilla" value={plantilla ?? ''} onChange={(e) => setElegida(Number(e.target.value))}>
              {plantillas.data?.map((p) => (
                <option key={p.id} value={p.id}>
                  {label(p.nombre)}
                </option>
              ))}
            </select>
          </div>
          <div className="acciones">
            <Button className="boton" isDisabled={busy || plantilla === undefined} onPress={() => onResumir(texto, plantilla!, guardado)}>
              {t('ia.transcripcion.resumir')}
            </Button>
            <Button className="boton-secundario" isDisabled={busy || plantilla === undefined} onPress={() => onGuardar(texto, plantilla!, guardado)}>
              {t('ia.transcripcion.guardarSinResumen')}
            </Button>
            <Button className="boton-secundario" isDisabled={busy} onPress={descartar}>
              {t('ia.transcripcion.descartar')}
            </Button>
          </div>
        </div>
      )}
    </section>
  )
}
