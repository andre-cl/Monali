/**
 * Tipo de un adjunto por su CONTENIDO, no por la extensión. Espejo de
 * backend/apps/records/filetype.py; spec/filetype-vectors.json comprueba que coinciden.
 * Corre en el navegador antes de cifrar: el servidor solo recibe bytes cifrados.
 */
const ALLOWED: Record<string, { magic: number[]; extensions: string[] }> = {
  'application/pdf': { magic: [0x25, 0x50, 0x44, 0x46, 0x2d], extensions: ['.pdf'] },
  'image/jpeg': { magic: [0xff, 0xd8, 0xff], extensions: ['.jpg', '.jpeg'] },
  'image/png': { magic: [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a], extensions: ['.png'] },
}

/** Audio de una sesión guardado con su nota (fase 13f). Solo entra por la transcripción:
 * el botón de adjuntos sigue aceptando únicamente documentos. */
const AUDIO: Record<string, { magic: number[]; extensions: string[] }> = {
  'audio/webm': { magic: [0x1a, 0x45, 0xdf, 0xa3], extensions: ['.webm'] }, // MediaRecorder en Chrome y Firefox
  'audio/ogg': { magic: [0x4f, 0x67, 0x67, 0x53], extensions: ['.ogg', '.oga', '.opus'] },
  'audio/mpeg': { magic: [0x49, 0x44, 0x33], extensions: ['.mp3'] },
  'audio/wav': { magic: [0x52, 0x49, 0x46, 0x46], extensions: ['.wav'] }, // y "WAVE" en el byte 8
  'audio/mp4': { magic: [0x66, 0x74, 0x79, 0x70], extensions: ['.m4a', '.mp4'] }, // en el byte 4; Safari
}

export type FileTypeErrorCode = 'tipo_no_permitido' | 'extension_no_coincide'

export class FileTypeError extends Error {
  readonly code: FileTypeErrorCode
  constructor(code: FileTypeErrorCode) {
    super(code)
    this.code = code
  }
}

// La especificación de PDF admite basura antes de "%PDF-" dentro del primer kilobyte.
export const HEAD_BYTES = 1024
const PDF_MARKER = [0x25, 0x50, 0x44, 0x46, 0x2d]

export function sniff(head: Uint8Array): string | null {
  const limit = Math.min(head.length, HEAD_BYTES) - PDF_MARKER.length
  for (let i = 0; i <= limit; i++) {
    if (PDF_MARKER.every((byte, j) => head[i + j] === byte)) return 'application/pdf'
  }
  for (const [mime, { magic }] of Object.entries(ALLOWED)) {
    if (head.length >= magic.length && magic.every((byte, i) => head[i] === byte)) return mime
  }
  return null
}

const at = (head: Uint8Array, offset: number, magic: number[]) => magic.every((byte, i) => head[offset + i] === byte)

export function sniffAudio(head: Uint8Array): string | null {
  if (at(head, 4, AUDIO['audio/mp4'].magic)) return 'audio/mp4'
  if (at(head, 0, AUDIO['audio/wav'].magic)) return at(head, 8, [0x57, 0x41, 0x56, 0x45]) ? 'audio/wav' : null
  return Object.keys(AUDIO).find((mime) => at(head, 0, AUDIO[mime].magic)) ?? null
}

/** Con `audio`, solo audio (el de la transcripción); sin él, solo documentos. */
export function check(filename: string, head: Uint8Array, audio = false): string {
  const table = audio ? AUDIO : ALLOWED
  const mime = audio ? sniffAudio(head) : sniff(head)
  if (mime === null) throw new FileTypeError('tipo_no_permitido')
  if (!table[mime].extensions.some((ext) => filename.toLowerCase().endsWith(ext))) {
    throw new FileTypeError('extension_no_coincide')
  }
  return mime
}

/** Nombre y tipo para descargar un adjunto ya descifrado. La API acepta cualquier sobre (el
 * servidor no ve el contenido), así que lo que subió otro cliente se revisa aquí otra vez. */
export function forDownload(filename: string, content: Uint8Array): { name: string; type: string } {
  const type = sniff(content) ?? sniffAudio(content)
  if (type === null) throw new FileTypeError('tipo_no_permitido')
  const { extensions } = ALLOWED[type] ?? AUDIO[type]
  const fits = extensions.some((ext) => filename.toLowerCase().endsWith(ext))
  return { name: fits ? filename : filename + extensions[0], type }
}

/** La firma no basta: true solo si este navegador decodifica el audio entero (fase 13h). El servidor
 * solo ve bytes cifrados, así que la revisión vive aquí. A 8 kHz y en mono para no retener un búfer
 * grande; sin decodificador (o con un error cualquiera) no se da por bueno. */
export async function decodes(audio: Blob): Promise<boolean> {
  try {
    await new OfflineAudioContext(1, 1, 8000).decodeAudioData(await audio.arrayBuffer())
    return true
  } catch {
    return false
  }
}

/** El audio de la sesión listo para guardarse, nombrado por su contenido; null si no es un audio que se pueda reproducir. */
export async function audioFile(audio: Blob): Promise<File | null> {
  const mime = sniffAudio(new Uint8Array(await audio.slice(0, HEAD_BYTES).arrayBuffer()))
  if (!mime || !(await decodes(audio))) return null
  return new File([audio], `sesion${AUDIO[mime].extensions[0]}`, { type: mime })
}
