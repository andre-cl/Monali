/** Descifra en el navegador lo que llevan el PDF y la exportación. */
import {
  decryptAddendum,
  decryptNote,
  decryptSection,
  noteSignatureStatus,
  type NoteOut,
  type TemplateDefinition,
} from '../records/client'
import { keyOf, type SectionEntry } from '../records/useRecord'
import type { NotaAbierta } from './datos'

/** La versión vigente de cada sección que este navegador puede abrir. */
export function abrirSecciones(uid: string, secciones: Record<string, SectionEntry>, keys: Map<string, Uint8Array>) {
  const out: Record<string, Record<string, unknown>> = {}
  for (const [s, e] of Object.entries(secciones)) {
    const key = keyOf(keys, e.sobre)
    if (key) out[s] = decryptSection<Record<string, unknown>>(key, uid, s, e.version, e.sobre)
  }
  return out
}

/** Las notas con su plantilla, su contenido, sus anexos y el estado de la firma. */
export function abrirNotas(
  uid: string,
  notas: NoteOut[],
  keys: Map<string, Uint8Array>,
  definicion: (n: NoteOut) => TemplateDefinition | undefined,
): NotaAbierta[] {
  return notas.flatMap((n) => {
    const key = keyOf(keys, n.sobre)
    const def = definicion(n)
    if (!key || !def) return []
    return [
      {
        nota: n,
        contenido: decryptNote(key, uid, n.uid, n.rev, n.sobre),
        definicion: def,
        firma: noteSignatureStatus(n, uid),
        anexos: n.anexos.flatMap((a) => {
          const k = keyOf(keys, a.sobre)
          return k ? [{ fecha: a.fecha, texto: decryptAddendum(k, uid, n.uid, a.uid, a.sobre) }] : []
        }),
      },
    ]
  })
}
