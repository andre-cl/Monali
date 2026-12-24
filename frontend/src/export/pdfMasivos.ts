/**
 * PDF masivos (fase 12d): cada archivo va como adjunto suelto al expediente más reciente
 * de su paciente (o a uno nuevo). Todo pasa por lo de siempre: el navegador cifra y firma, el
 * servidor revisa tipo, tamaño y firma, y deja la bitácora.
 */
import { api } from '../api/client'
import { keyring } from '../crypto/keyring'
import type { SignedGrant } from '../crypto/trust'
import { uploadAttachment } from '../records/attachments'
import { openRecordKeys } from '../records/client'
import { openRecord } from '../records/openRecord'
import { latestRecord } from '../today/moments'

type Candidato = { id: number; nombres: string; apellidos: string; pais?: Record<string, string> }

const palabras = (s: string) =>
  s
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean)

/** El paciente cuyo nombre completo (todas sus palabras) o CURP aparece en el archivo; si no hay uno solo, null. */
export function asignar(archivo: string, pacientes: Candidato[]): number | null {
  const en = new Set(palabras(archivo.replace(/\.pdf$/i, '')))
  const hits = pacientes.filter(
    (p) =>
      palabras(`${p.nombres} ${p.apellidos}`).every((w) => en.has(w)) ||
      Object.values(p.pais ?? {}).some((v) => v && en.has(v.toLowerCase())),
  )
  return hits.length === 1 ? hits[0].id : null
}

/** Sube un PDF al expediente más reciente del paciente; si no tiene, abre uno. Lanza ApiError. */
export async function subirPdf(pacienteId: number, archivo: File): Promise<void> {
  const me = keyring.current()
  if (!me) throw new Error('llaves_cerradas')
  const uid =
    latestRecord(await api<{ uid: string; creado: string }[]>(`/api/expedientes?paciente=${pacienteId}`)) ??
    (await openRecord([pacienteId]))
  const detalle = await api<{ version_llave: number; llaves: (SignedGrant & { version: number })[] }>(`/api/expedientes/${uid}`)
  const vigente = detalle.llaves.find((k) => k.version === detalle.version_llave)
  const llave = vigente && openRecordKeys([vigente], me, me.trust).get(vigente.key_id)
  if (!vigente || !llave) throw new Error('sin_llave')
  await uploadAttachment({ keyId: vigente.key_id, key: llave }, uid, archivo)
}
