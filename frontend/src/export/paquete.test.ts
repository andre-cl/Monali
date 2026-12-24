// @vitest-environment node
import sodium from 'libsodium-wrappers-sumo'
import { beforeAll, describe, expect, it } from 'vitest'

import { ready } from '../crypto/envelope'
import { abrirPaquete, cifrarPaquete, MAGIC, PaqueteError, type Entrada } from './paquete'

const FRASE = 'una frase larga para el paquete 2026'
const KDF = { ops: 1, mem: 8192 }
const enc = new TextEncoder()
let grande: Uint8Array

beforeAll(async () => {
  await ready
  grande = sodium.randombytes_buf(150_000) // tres trozos de 64 KiB
})

const entradas = (): Entrada[] => [
  ['capa-a.json', enc.encode('{"pacientes":[]}')],
  ['adjuntos/vacio', new Uint8Array()],
  ['adjuntos/grande', grande],
]

async function bytesDe(blob: Blob) {
  return new Uint8Array(await blob.arrayBuffer())
}

async function paquete() {
  return bytesDe(cifrarPaquete(entradas(), { conteos: { pacientes: 0 } }, FRASE, KDF))
}

function codigo(fn: () => unknown): string {
  try {
    fn()
  } catch (error) {
    if (error instanceof PaqueteError) return error.code
    throw error
  }
  return 'sin error'
}

describe('paquete Monali', () => {
  it('ida y vuelta: mismas entradas y manifiesto con sha256 de cada una', async () => {
    const bytes = await paquete()
    expect(bytes.slice(0, MAGIC.length)).toEqual(MAGIC)
    const { manifest, entradas: abiertas } = abrirPaquete(bytes, FRASE)
    expect([...abiertas.keys()]).toEqual(['capa-a.json', 'adjuntos/vacio', 'adjuntos/grande'])
    expect(abiertas.get('adjuntos/grande')).toEqual(grande)
    expect(abiertas.get('adjuntos/vacio')).toEqual(new Uint8Array())
    expect(manifest.formato).toBe('monali-paquete')
    expect(manifest.version).toBe(1)
    expect(manifest.conteos).toEqual({ pacientes: 0 })
    expect(manifest.archivos['adjuntos/grande']).toEqual({
      sha256: sodium.to_hex(sodium.crypto_hash_sha256(grande)),
      bytes: grande.length,
    })
  })

  it('una frase incorrecta se rechaza como frase', async () => {
    const bytes = await paquete()
    expect(codigo(() => abrirPaquete(bytes, 'otra frase cualquiera 2026'))).toBe('frase')
  })

  it('un byte cambiado, un archivo cortado o bytes de más se rechazan como alterado', async () => {
    const bytes = await paquete()
    const cambiado = bytes.slice()
    cambiado[cambiado.length - 70_000] ^= 1
    expect(codigo(() => abrirPaquete(cambiado, FRASE))).toBe('alterado')
    expect(codigo(() => abrirPaquete(bytes.slice(0, bytes.length - 100), FRASE))).toBe('alterado')
    const sobrante = new Uint8Array([...bytes, 1, 2, 3])
    expect(codigo(() => abrirPaquete(sobrante, FRASE))).toBe('alterado')
  })

  it('la cabecera va autenticada: cambiar los parámetros no pasa', async () => {
    const bytes = await paquete()
    const otra = bytes.slice()
    otra[MAGIC.length + 16] = 2 // opslimit 1 -> 2: otra llave
    expect(codigo(() => abrirPaquete(otra, FRASE))).toBe('frase')
  })

  it('otro formato o una versión futura se rechazan antes de derivar la llave', async () => {
    const bytes = await paquete()
    expect(codigo(() => abrirPaquete(enc.encode('PK\x03\x04 un zip cualquiera'), FRASE))).toBe('formato')
    const futura = bytes.slice()
    futura[MAGIC.length - 1] = 2
    expect(codigo(() => abrirPaquete(futura, FRASE))).toBe('version')
  })

  it('parámetros de Argon2id desmedidos se rechazan sin derivar', async () => {
    const bytes = await paquete()
    const caro = bytes.slice()
    new DataView(caro.buffer).setBigUint64(MAGIC.length + 16 + 8, 64n * 1024n ** 3n, true)
    expect(codigo(() => abrirPaquete(caro, FRASE))).toBe('formato')
  })

  it('el manifiesto debe cuadrar con las entradas', () => {
    expect(() => cifrarPaquete([['manifest.json', new Uint8Array()]], {}, FRASE, KDF)).toThrow()
  })
})

