/**
 * Paquete Monali-a-Monali (fase 12a). Solo libsodium: Argon2id para la llave y
 * secretstream (XChaCha20-Poly1305) para el contenido, igual que los respaldos del servidor.
 *
 *   MAGIC(16, el último byte es la versión) | salt(16) | opslimit u64 | memlimit u64
 *   | cabecera secretstream(24) | trozos de 64 KiB (+17), el último con TAG_FINAL
 *
 * Cada trozo lleva como datos asociados los 48 bytes de antes de la cabecera: cambiar la sal o
 * los límites no pasa. Dentro, entradas `u32 largo_nombre | nombre | u64 largo | datos`, y al
 * final `manifest.json` con el sha256 de cada entrada (lo comprueba la importación de 12c).
 */
import sodium, { type StateAddress } from 'libsodium-wrappers-sumo'

import { deriveMaster } from '../crypto/keys'

export const VERSION = 1
export const MAGIC = new Uint8Array([...new TextEncoder().encode('MONALI-PAQUETE\0'), VERSION])
const PREFIJO = 48 // MAGIC + salt + opslimit + memlimit
const CABECERA = PREFIJO + 24
const TROZO = 64 * 1024
const ABYTES = 17
// Un archivo armado a mano no debe poder pedirle al navegador gigas de memoria.
const MAX_OPS = 16
const MAX_MEM = 1024 ** 3
export const MANIFIESTO = 'manifest.json'

export type Entrada = [nombre: string, datos: Uint8Array]
export type Codigo = 'formato' | 'version' | 'frase' | 'alterado'

export class PaqueteError extends Error {
  readonly code: Codigo
  constructor(code: Codigo) {
    super(code)
    this.code = code
  }
}

export interface Manifiesto {
  formato: 'monali-paquete'
  version: number
  creado: string
  archivos: Record<string, { sha256: string; bytes: number }>
  [extra: string]: unknown
}

const enc = new TextEncoder()
const sha256 = (datos: Uint8Array) => sodium.to_hex(sodium.crypto_hash_sha256(datos))

function marco(nombre: string, datos: Uint8Array): Uint8Array {
  const n = enc.encode(nombre)
  const out = new Uint8Array(4 + n.length + 8 + datos.length)
  const v = new DataView(out.buffer)
  v.setUint32(0, n.length, true)
  out.set(n, 4)
  v.setBigUint64(4 + n.length, BigInt(datos.length), true)
  out.set(datos, 12 + n.length)
  return out
}

/** Cifra las entradas y agrega el manifiesto (con `extra`: conteos, organización, etc.). */
export function cifrarPaquete(
  entradas: Entrada[],
  extra: Record<string, unknown>,
  frase: string,
  kdf: { ops: number; mem: number },
): Blob {
  const archivos: Manifiesto['archivos'] = {}
  for (const [nombre, datos] of entradas) {
    if (nombre === MANIFIESTO || nombre in archivos) throw new Error(`entrada repetida: ${nombre}`)
    archivos[nombre] = { sha256: sha256(datos), bytes: datos.length }
  }
  const manifest: Manifiesto = { ...extra, formato: 'monali-paquete', version: VERSION, creado: new Date().toISOString(), archivos }

  const salt = sodium.randombytes_buf(16)
  const prefijo = new Uint8Array(PREFIJO)
  const v = new DataView(prefijo.buffer)
  prefijo.set(MAGIC)
  prefijo.set(salt, 16)
  v.setBigUint64(32, BigInt(kdf.ops), true)
  v.setBigUint64(40, BigInt(kdf.mem), true)
  const llave = deriveMaster(frase, salt, kdf.ops, kdf.mem)
  const { state, header } = sodium.crypto_secretstream_xchacha20poly1305_init_push(llave)
  sodium.memzero(llave)

  const partes: BlobPart[] = [prefijo, header as BlobPart]
  let pendiente = new Uint8Array()
  // Corta en trozos de 64 KiB; el último (con TAG_FINAL) se queda con el resto, aunque sea vacío.
  const empujar = (datos: Uint8Array, fin: boolean) => {
    const todo = new Uint8Array(pendiente.length + datos.length)
    todo.set(pendiente)
    todo.set(datos, pendiente.length)
    let desde = 0
    while (todo.length - desde > TROZO || (!fin && todo.length - desde === TROZO)) {
      partes.push(push(state, todo.subarray(desde, desde + TROZO), prefijo, false))
      desde += TROZO
    }
    pendiente = todo.slice(desde)
    if (fin) partes.push(push(state, pendiente, prefijo, true))
  }
  for (const [nombre, datos] of entradas) empujar(marco(nombre, datos), false)
  empujar(marco(MANIFIESTO, enc.encode(JSON.stringify(manifest))), true)
  return new Blob(partes, { type: 'application/octet-stream' })
}

function push(state: StateAddress, datos: Uint8Array, ad: Uint8Array, fin: boolean): BlobPart {
  const tag = fin
    ? sodium.crypto_secretstream_xchacha20poly1305_TAG_FINAL
    : sodium.crypto_secretstream_xchacha20poly1305_TAG_MESSAGE
  return sodium.crypto_secretstream_xchacha20poly1305_push(state, datos, ad, tag) as BlobPart
}

/** Abre y verifica un paquete. Lanza PaqueteError con un código que la interfaz traduce. */
export function abrirPaquete(bytes: Uint8Array, frase: string): { manifest: Manifiesto; entradas: Map<string, Uint8Array> } {
  if (bytes.length < CABECERA || !MAGIC.slice(0, -1).every((b, i) => bytes[i] === b)) throw new PaqueteError('formato')
  if (bytes[MAGIC.length - 1] !== VERSION) throw new PaqueteError('version')
  const prefijo = bytes.slice(0, PREFIJO)
  const v = new DataView(prefijo.buffer)
  const ops = v.getBigUint64(32, true)
  const mem = v.getBigUint64(40, true)
  if (ops < 1n || ops > MAX_OPS || mem < 8192n || mem > MAX_MEM) throw new PaqueteError('formato')
  const llave = deriveMaster(frase, prefijo.slice(16, 32), Number(ops), Number(mem))
  const state = sodium.crypto_secretstream_xchacha20poly1305_init_pull(bytes.slice(PREFIJO, CABECERA), llave)
  sodium.memzero(llave)

  const claro: Uint8Array[] = []
  let pos = CABECERA
  let final = false
  while (!final) {
    if (pos >= bytes.length) throw new PaqueteError('alterado') // cortado: nunca llegó TAG_FINAL
    const fin = Math.min(pos + TROZO + ABYTES, bytes.length)
    let r: { message: Uint8Array; tag: number } | false
    try {
      r = sodium.crypto_secretstream_xchacha20poly1305_pull(state, bytes.subarray(pos, fin), prefijo)
    } catch {
      r = false
    }
    // Si el primer trozo no abre, lo más probable es la frase; después, el archivo cambió.
    if (!r) throw new PaqueteError(pos === CABECERA ? 'frase' : 'alterado')
    claro.push(r.message)
    final = r.tag === sodium.crypto_secretstream_xchacha20poly1305_TAG_FINAL
    pos = fin
  }
  if (pos !== bytes.length) throw new PaqueteError('alterado')
  return leerEntradas(claro)
}

function leerEntradas(trozos: Uint8Array[]) {
  const total = trozos.reduce((n, t) => n + t.length, 0)
  const todo = new Uint8Array(total)
  let i = 0
  for (const t of trozos) todo.set(t, (i += t.length) - t.length)
  const v = new DataView(todo.buffer)
  const dec = new TextDecoder('utf-8', { fatal: true })
  const entradas = new Map<string, Uint8Array>()
  let pos = 0
  try {
    while (pos < total) {
      const n = v.getUint32(pos, true)
      const nombre = dec.decode(todo.subarray(pos + 4, pos + 4 + n))
      const largo = Number(v.getBigUint64(pos + 4 + n, true))
      const desde = pos + 12 + n
      if (desde + largo > total || entradas.has(nombre)) throw new PaqueteError('alterado')
      entradas.set(nombre, todo.slice(desde, desde + largo))
      pos = desde + largo
    }
  } catch {
    throw new PaqueteError('alterado')
  }
  const crudo = entradas.get(MANIFIESTO)
  if (!crudo || [...entradas.keys()].at(-1) !== MANIFIESTO) throw new PaqueteError('alterado')
  entradas.delete(MANIFIESTO)
  let manifest: Manifiesto
  try {
    manifest = JSON.parse(dec.decode(crudo)) as Manifiesto
  } catch {
    throw new PaqueteError('alterado')
  }
  const esperados = Object.keys(manifest.archivos ?? {})
  const cuadra =
    esperados.length === entradas.size &&
    esperados.every((n) => {
      const d = entradas.get(n)
      return d !== undefined && manifest.archivos[n].bytes === d.length && manifest.archivos[n].sha256 === sha256(d)
    })
  if (!cuadra) throw new PaqueteError('alterado')
  return { manifest, entradas }
}
