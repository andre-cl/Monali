/**
 * Transcripción de sesiones (fase 13e). El audio solo vive en memoria del navegador: va
 * al servidor en el cuerpo crudo (que tampoco lo guarda) o, en E2E, directo al servicio local, y
 * se descarta. La transcripción y el resumen se cifran aquí, dentro del sobre de un borrador NUEVO.
 */
import { api } from '../api/client'
import { uploadAttachment } from '../records/attachments'
import { encryptNote, type TemplateDefinition } from '../records/client'

export type Directo = { base_url: string; modelo: string }
export type TranscripcionEstado = { local: boolean; directo: Directo | null; guardar_audio: boolean }

/** E2E: el audio sale del navegador al servicio local (whisper.cpp, faster-whisper) sin la cookie de Monali. */
export async function transcribirDirecto(directo: Directo, audio: Blob): Promise<string> {
  const form = new FormData()
  form.append('model', directo.modelo)
  form.append('language', 'es')
  form.append('response_format', 'json')
  form.append('file', audio, `sesion.${extension(audio.type)}`)
  const res = await fetch(`${directo.base_url.replace(/\/$/, '')}/audio/transcriptions`, { method: 'POST', body: form, credentials: 'omit' })
  if (!res.ok) throw new Error(`transcripción local: ${res.status}`)
  const data = (await res.json()) as { text?: unknown }
  if (typeof data.text !== 'string') throw new Error('transcripción local: respuesta inesperada')
  return data.text
}

// Los servicios deciden el formato por la extensión: audio/webm;codecs=opus -> webm, audio/x-wav -> wav.
export const extension = (type: string) => type.split(';')[0].split('/')[1]?.replace(/^x-/, '') || 'webm'

export async function transcribir(uid: string, estado: TranscripcionEstado, audio: Blob): Promise<string> {
  if (estado.directo) {
    await api(`/api/ia/expedientes/${uid}/transcripcion/uso`, { method: 'POST' })
    return transcribirDirecto(estado.directo, audio)
  }
  const out = await api<{ texto: string }>(`/api/ia/expedientes/${uid}/transcribir?confirmado=true`, { method: 'POST', body: audio })
  return out.texto
}

export class SinCampoDeTexto extends Error {}

/**
 * Crea un borrador NUEVO (rev 1, uid nuevo) con la transcripción y, si hay, el resumen. Nunca firma:
 * eso lo hace el terapeuta después de revisar. Con `audio` (interruptor encendido, fase 13f), lo
 * sube cifrado como adjunto de ese borrador. Devuelve el uid de la nota.
 */
export async function crearBorrador(
  uid: string,
  latest: { key: Uint8Array; keyId: string },
  plantilla: number,
  transcripcion: string,
  resumen = '',
  audio: File | null = null,
): Promise<string> {
  const version = await api<{ version: number; definicion: TemplateDefinition }>(`/api/plantillas/${plantilla}`)
  const campos = version.definicion.campos
  // shortcut: el resumen entero cae en un solo campo; repartirlo por campos pediría salida estructurada.
  const campo = campos.find((f) => f.tipo === 'texto_enriquecido') ?? campos.find((f) => f.tipo === 'texto_corto')
  if (resumen && !campo) throw new SinCampoDeTexto()
  const nota = crypto.randomUUID()
  const values = resumen && campo ? { [campo.id]: resumen } : {}
  const body = encryptNote(
    latest.key,
    latest.keyId,
    uid,
    nota,
    1,
    version.definicion,
    values,
    { templateId: plantilla, templateVersion: version.version, complete: false },
    { transcripcion, ia: true },
  )
  await api(`/api/expedientes/${uid}/notas/${nota}`, { method: 'PUT', body })
  if (audio) await uploadAttachment(latest, uid, audio, { nota }, true)
  return nota
}
