/**
 * Importar un paquete Monali (fase 12c) en una organización vacía.
 *
 * La frase abre el paquete aquí; las llaves de expediente nunca salen del navegador: cada versión
 * se vuelve a envolver para quien importa (mismo key_id), y los sobres suben tal cual. Así los
 * hashes y las firmas de las notas siguen valiendo en la instancia nueva.
 */
import { api, csrfToken, ApiError } from '../api/client'
import { b64d } from '../crypto/keys'
import { newRecord } from '../records/client'
import type { CapaA, Expediente } from './exportar'
import { abrirPaquete, PaqueteError, type Manifiesto } from './paquete'

export type ExpPaquete = Expediente & { llaves_abiertas: Record<string, string> }

export interface Abierto {
  manifest: Manifiesto
  capaA: CapaA & Record<string, unknown>
  expedientes: ExpPaquete[]
  adjuntos: Map<string, Uint8Array>
}

export interface Yo {
  userId: number
  publicKey: Uint8Array
  privateKey: Uint8Array
}

const dec = new TextDecoder()
// Debajo del tope del cuerpo de una petición (el del adjunto más grande, 10 MB por omisión).
const PAGINA = 4 * 1024 * 1024

/** Abre y verifica el paquete. Lanza PaqueteError (formato, version, frase, alterado). */
export function leer(bytes: Uint8Array, frase: string): Abierto {
  const { manifest, entradas } = abrirPaquete(bytes, frase)
  const json = (nombre: string): unknown => {
    const datos = entradas.get(nombre)
    if (!datos) throw new PaqueteError('alterado')
    return JSON.parse(dec.decode(datos))
  }
  const expedientes: ExpPaquete[] = []
  const adjuntos = new Map<string, Uint8Array>()
  for (const [nombre, datos] of entradas) {
    if (nombre.startsWith('expedientes/')) expedientes.push(json(nombre) as ExpPaquete)
    else if (nombre.startsWith('adjuntos/')) adjuntos.set(nombre.slice('adjuntos/'.length), datos)
  }
  return { manifest, capaA: json('capa-a.json') as Abierto['capaA'], expedientes, adjuntos }
}

/** Cada versión de la llave, envuelta para mí y, si la clínica es dueña, con su copia de organización. */
export function llaves(exp: ExpPaquete, yo: Yo, orgKey: { keyId: string; key: Uint8Array } | null) {
  return Object.entries(exp.llaves_abiertas)
    .map(([keyId, llave]) => {
      const version = Number(keyId.split(':').at(-1))
      const body = newRecord(b64d(llave), { [yo.userId]: yo.publicKey }, { signerPrivate: yo.privateKey, recordUid: exp.uid, version, orgKey })
      return { version, copia_org: body.copia_org, entregas: body.entregas, firmas: body.firmas }
    })
    .sort((a, b) => a.version - b.version)
}

/** Los adjuntos que se importan: sueltos y los de notas que vienen en el paquete (no los de borradores ajenos). */
export function adjuntosDe(exp: ExpPaquete) {
  const notas = new Set(exp.notas.map((n) => n.uid))
  return exp.adjuntos.filter((a) => !a.nota || notas.has(a.nota))
}

async function subirAdjunto(uid: string, exp: string, adjunto: string, datos: Uint8Array) {
  const r = await fetch(`/api/importaciones/${uid}/adjuntos/${exp}/${adjunto}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/octet-stream', 'X-CSRFToken': await csrfToken() },
    credentials: 'same-origin',
    body: datos as BodyInit,
  })
  if (!r.ok) throw new ApiError(r.status, (await r.json().catch(() => ({}))) as Record<string, unknown>)
}

/** Sube todo y devuelve cuántos expedientes no traían llave (no se importan). */
export async function importar(
  a: Abierto,
  yo: Yo,
  orgKey: { keyId: string; key: Uint8Array } | null,
  avance: (hechos: number, total: number) => void,
): Promise<{ sinLlave: number }> {
  // Un expediente que quien exportó no pudo abrir no trae llaves: no hay cómo leerlo aquí.
  const conLlave = a.expedientes.filter((e) => Object.keys(e.llaves_abiertas ?? {}).length > 0)
  const c = a.capaA
  const conteos = { pacientes: c.pacientes.length, citas: c.citas.length, pagos: c.pagos.length, gastos: c.gastos.length, expedientes: conLlave.length }
  const { uid } = await api<{ uid: string }>('/api/importaciones', { method: 'POST', body: { capa_a: c, conteos } })
  let pagina: unknown[] = []
  let tamano = 0
  let hechos = 0
  const enviar = async () => {
    if (!pagina.length) return
    await api(`/api/importaciones/${uid}/expedientes`, { method: 'POST', body: { expedientes: pagina } })
    hechos += pagina.length
    avance(hechos, conLlave.length)
    pagina = []
    tamano = 0
  }
  for (const exp of conLlave) {
    for (const adj of adjuntosDe(exp)) {
      const datos = a.adjuntos.get(adj.uid)
      if (!datos) throw new PaqueteError('alterado')
      await subirAdjunto(uid, exp.uid, adj.uid, datos)
    }
    // Las llaves abiertas nunca salen del navegador; las entregas de la otra instancia no sirven aquí.
    const cuerpo: Record<string, unknown> = { ...exp, adjuntos: adjuntosDe(exp), llaves: llaves(exp, yo, orgKey) }
    delete cuerpo.llaves_abiertas
    const n = JSON.stringify(cuerpo).length
    if (tamano + n > PAGINA) await enviar()
    pagina.push(cuerpo)
    tamano += n
  }
  await enviar()
  await api(`/api/importaciones/${uid}/terminar`, { method: 'POST' })
  return { sinLlave: a.expedientes.length - conLlave.length }
}
