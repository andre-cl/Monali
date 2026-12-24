type Entry = [string, unknown]

// Claves que solo sirven para cruzar con otros registros: van en «Datos técnicos».
const TECHNICAL = new Set(['sha256', 'key_id', 'nota', 'expediente', 'adjunto', 'tarea', 'anexo', 'rev', 'version', 'clave'])
const IDENTIFIER = /^[0-9a-f-]{20,}$/i

/** Lo que una persona lee en la bitácora, separado de los identificadores (hashes, uuids, llaves). */
export function splitAuditData(data: Record<string, unknown>): { shown: Entry[]; technical: Entry[] } {
  const shown: Entry[] = []
  const technical: Entry[] = []
  for (const [k, v] of Object.entries(data)) {
    ;(TECHNICAL.has(k) || (typeof v === 'string' && IDENTIFIER.test(v)) ? technical : shown).push([k, v])
  }
  return { shown, technical }
}
