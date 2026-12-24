/**
 * Exportación (fase 12a). El servidor entrega capa A y sobres; aquí se arma el archivo.
 *
 * - Paquete Monali: los sobres tal cual + las llaves de expediente, todo bajo la frase. La
 *   importación (12c) los vuelve a subir sin recifrar: hashes y firmas siguen valiendo.
 * - Copia abierta: lo mismo ya descifrado, en JSON, CSV, Markdown por nota y PDF por expediente.
 */
import type { QueryClient } from '@tanstack/react-query'

import { api } from '../api/client'
import { keyring } from '../crypto/keyring'
import { b64e } from '../crypto/keys'
import { csv } from '../dashboard/panel'
import i18n from '../i18n'
import { abrirNotas, abrirSecciones } from '../pdf/abrir'
import { construir, notaMarkdown, type Datos } from '../pdf/datos'
import type { Patient } from '../patients/types'
import {
  decryptAttachment,
  decryptAttachmentMeta,
  decryptConsent,
  decryptResult,
  decryptTask,
  openRecordKeys,
  parentOf,
  type AttachmentOut,
  type NoteOut,
  type TemplateDefinition,
} from '../records/client'
import { keyOf, type RecordDetail, type SectionEntry } from '../records/useRecord'
import { cifrarPaquete, type Entrada } from './paquete'
import { zip } from './zip'

type Fila = Record<string, unknown> & { uid: string; sobre: string }

export interface Expediente extends RecordDetail {
  historial: (SectionEntry & { seccion: string })[]
  notas: NoteOut[]
  pruebas: Fila[]
  consentimientos: Fila[]
  tareas: (Fila & { rev: number })[]
}

export interface CapaA {
  pacientes: Patient[]
  tipos: Record<string, unknown>[]
  citas: { uid: string; inicio: string; fin: string; paciente: number; terapeuta: number; tipo: number; estado: string }[]
  pagos: Record<string, unknown>[]
  gastos: Record<string, unknown>[]
}

export interface Reunido {
  uid: string
  capaA: CapaA
  expedientes: { exp: Expediente; keys: Map<string, Uint8Array> }[]
  sinLlave: number // expedientes que este navegador no pudo abrir: solo salen sus sobres
  adjuntos: Map<string, Uint8Array> // uid -> sobre del contenido, tal cual
  plantillas: Map<string, TemplateDefinition> // "id-versión"
}

const enc = new TextEncoder()
const json = (v: unknown) => enc.encode(JSON.stringify(v, null, 2))
const plantilla = (n: NoteOut) => `${n.plantilla}-${n.version_plantilla}`

/** Con una exportación aprobada (`uid`), baja todo lo que la persona puede leer. Cada entrega queda en la bitácora. */
export async function reunir(client: QueryClient, uid: string, avance: (hechos: number) => void): Promise<Reunido> {
  const me = keyring.current()
  if (!me) throw new Error('llavero cerrado')
  const capaA = await api<CapaA>(`/api/exportaciones/${uid}/capa-a`)
  const expedientes: Reunido['expedientes'] = []
  let sinLlave = 0
  for (let despues: number | null = 0; despues !== null; ) {
    const page: { expedientes: Expediente[]; siguiente: number | null } = await api(`/api/exportaciones/${uid}/expedientes?despues=${despues}`)
    for (const exp of page.expedientes) {
      let keys = new Map<string, Uint8Array>()
      try {
        keys = openRecordKeys(exp.llaves, me, me.trust)
      } catch {
        sinLlave++ // firma de la entrega que no verifica: no se usa esa llave
      }
      expedientes.push({ exp, keys })
    }
    avance(expedientes.length)
    despues = page.siguiente
  }
  const plantillas = new Map<string, TemplateDefinition>()
  for (const n of expedientes.flatMap((e) => e.exp.notas)) {
    if (plantillas.has(plantilla(n))) continue
    const v = await client.fetchQuery({
      queryKey: ['plantilla', n.plantilla, n.version_plantilla],
      queryFn: () => api<{ definicion: TemplateDefinition }>(`/api/plantillas/${n.plantilla}/versiones/${n.version_plantilla}`),
    })
    plantillas.set(plantilla(n), v.definicion)
  }
  const adjuntos = new Map<string, Uint8Array>()
  for (const { exp } of expedientes) {
    for (const a of exp.adjuntos) {
      const r = await fetch(`/api/expedientes/${exp.uid}/adjuntos/${a.uid}`, { credentials: 'same-origin' })
      if (!r.ok) throw new Error(`adjunto ${a.uid}: HTTP ${r.status}`)
      adjuntos.set(a.uid, new Uint8Array(await r.arrayBuffer()))
    }
  }
  return { uid, capaA, expedientes, sinLlave, adjuntos, plantillas }
}

function conteos(r: Reunido) {
  const exps = r.expedientes.map((e) => e.exp)
  const notas = exps.flatMap((e) => e.notas)
  return {
    pacientes: r.capaA.pacientes.length,
    citas: r.capaA.citas.length,
    pagos: r.capaA.pagos.length,
    gastos: r.capaA.gastos.length,
    expedientes: exps.length,
    notas: notas.length,
    anexos: notas.reduce((s, n) => s + n.anexos.length, 0),
    adjuntos: r.adjuntos.size,
    pruebas: exps.reduce((s, e) => s + e.pruebas.length, 0),
    consentimientos: exps.reduce((s, e) => s + e.consentimientos.length, 0),
    tareas: exps.reduce((s, e) => s + e.tareas.length, 0),
  }
}

export interface Quien {
  organizacion: string
  nombre: string
}

/** El paquete cifrado: sobres originales + llaves de expediente abiertas, bajo la frase. */
export function paquete(r: Reunido, quien: Quien, frase: string, kdf: { ops: number; mem: number }): Blob {
  const entradas: Entrada[] = [['capa-a.json', json(r.capaA)]]
  for (const { exp, keys } of r.expedientes) {
    const llaves = Object.fromEntries([...keys].map(([id, k]) => [id, b64e(k)]))
    entradas.push([`expedientes/${exp.uid}.json`, json({ ...exp, llaves_abiertas: llaves })])
  }
  for (const [uid, datos] of r.adjuntos) entradas.push([`adjuntos/${uid}`, datos])
  for (const [id, def] of r.plantillas) entradas.push([`plantillas/${id}.json`, json(def)])
  const extra = {
    app: __APP_VERSION__,
    exportacion: r.uid,
    organizacion: quien.organizacion,
    exporto: quien.nombre,
    conteos: conteos(r),
  }
  return cifrarPaquete(entradas, extra, frase, kdf)
}

// Un dato que no abre (llave rotada sin entrega, sobre dañado) no detiene la copia: se omite.
function intenta<T>(fn: () => T): T[] {
  try {
    return [fn()]
  } catch {
    return []
  }
}

const seguro = (nombre: string) => nombre.replace(/[\\/:*?"<>|\0]/g, '_')

/** La copia abierta, sin cifrar. `pdf` arma el PDF de cada expediente (en pruebas, uno falso). */
export async function abierta(r: Reunido, quien: Quien, pdf: (d: Datos) => Promise<Blob>): Promise<Blob> {
  const t = i18n.t.bind(i18n)
  const porId = new Map(r.capaA.pacientes.map((p) => [p.id, p]))
  const archivos: [string, Uint8Array][] = []
  const expedientes = []
  const ahora = new Date().toISOString()
  for (const { exp, keys } of r.expedientes) {
    const uid = exp.uid
    const secciones = abrirSecciones(uid, exp.secciones, keys)
    const notas = abrirNotas(uid, exp.notas, keys, (n) => r.plantillas.get(plantilla(n)))
    const abre = <T>(sobre: string, fn: (k: Uint8Array) => T) => {
      const k = keyOf(keys, sobre)
      return k ? intenta(() => fn(k)) : []
    }
    for (const n of notas) {
      const fecha = (n.nota.fecha_firma ?? n.nota.creada).slice(0, 10)
      archivos.push([`notas/${uid}/${fecha}-${n.nota.uid}.md`, enc.encode(notaMarkdown(n))])
    }
    for (const a of exp.adjuntos as AttachmentOut[]) {
      const datos = r.adjuntos.get(a.uid)
      const abierto = datos && abre(a.meta, (k) => ({
        meta: decryptAttachmentMeta(k, uid, a.uid, a.meta, parentOf(a)),
        plano: decryptAttachment(k, uid, a.uid, datos, parentOf(a)),
      }))[0]
      if (abierto) archivos.push([`adjuntos/${uid}/${a.uid}-${seguro(abierto.meta.nombre)}`, abierto.plano])
    }
    const pacientes = exp.pacientes.flatMap((id) => porId.get(id) ?? [])
    const firmadas = notas.filter((n) => n.nota.firmada)
    const datosPdf = construir({ tipo: 'expediente', organizacion: quien.organizacion, yo: { nombre: quien.nombre, cedula: '' }, pacientes, secciones, notas: firmadas, ahora })
    // shortcut: un PDF tras otro; con miles de expedientes tarda, pasar a un worker si estorba.
    archivos.push([`pdf/${uid}.pdf`, new Uint8Array(await (await pdf(datosPdf)).arrayBuffer())])
    expedientes.push({
      uid,
      pacientes: exp.pacientes,
      secciones,
      notas: notas.map((n) => ({ uid: n.nota.uid, plantilla: plantilla(n.nota), firmada: n.nota.firmada, fecha_firma: n.nota.fecha_firma, sha256: n.nota.sha256, firma: n.firma, autor: n.nota.autor_nombre, contenido: n.contenido, anexos: n.anexos })),
      pruebas: exp.pruebas.flatMap((x) => abre(x.sobre, (k) => ({ ...x, sobre: undefined, contenido: decryptResult(k, uid, x.uid, x.sobre) }))),
      consentimientos: exp.consentimientos.flatMap((x) => abre(x.sobre, (k) => ({ ...x, sobre: undefined, contenido: decryptConsent(k, uid, x.uid, x.sobre) }))),
      tareas: exp.tareas.flatMap((x) => abre(x.sobre, (k) => ({ ...x, sobre: undefined, texto: decryptTask(k, uid, x.uid, x.rev, x.sobre) }))),
    })
  }
  const campo = (k: string) => t(`pacientes.campos.${k}`)
  const columnasP = ['nombres', 'apellidos', 'fecha_nacimiento', 'sexo', 'telefono', 'email', 'domicilio'] as const
  const pacientesCsv = csv(
    ['id', ...columnasP.map(campo), t('exportar.csv.alta'), t('exportar.csv.archivado')],
    r.capaA.pacientes.map((p) => [p.id, ...columnasP.map((c) => String(p[c] ?? '')), p.alta, p.archivado ?? '']),
  )
  const citasCsv = csv(
    ['uid', t('exportar.csv.inicio'), t('exportar.csv.fin'), t('exportar.csv.paciente'), t('exportar.csv.terapeuta'), t('exportar.csv.tipo'), t('exportar.csv.estado')],
    r.capaA.citas.map((c) => [c.uid, c.inicio, c.fin, c.paciente, c.terapeuta, c.tipo, c.estado]),
  )
  const datosJson = { formato: 'monali-abierta', version: 1, app: __APP_VERSION__, creado: ahora, exportacion: r.uid, organizacion: quien.organizacion, conteos: conteos(r), capa_a: r.capaA, expedientes }
  return zip([['datos.json', json(datosJson)], ['pacientes.csv', enc.encode(pacientesCsv)], ['citas.csv', enc.encode(citasCsv)], ...archivos])
}
