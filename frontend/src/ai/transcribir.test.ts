// @vitest-environment node
import sodium from 'libsodium-wrappers-sumo'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ready } from '../crypto/envelope'
import { keyring } from '../crypto/keyring'
import { newKeypair } from '../crypto/keys'
import { decryptNote, recordKeyId } from '../records/client'
import { crearBorrador, extension } from './transcribir'

const DEFINICION = {
  clave: 'soap',
  nombre: 'SOAP',
  campos: [
    { id: 'riesgo', tipo: 'si_no', etiqueta: 'Riesgo' },
    { id: 'subjetivo', tipo: 'texto_enriquecido', etiqueta: 'Subjetivo' },
  ],
}

type Llamada = { url: string; method: string; body: unknown }

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('Borrador de una transcripción', () => {
  it('el borrador es nuevo, lleva la transcripción y la marca de IA, y nunca se firma', async () => {
    await ready
    vi.stubGlobal('document', { cookie: 'csrftoken=prueba' }) // entorno node: sin DOM
    const key = sodium.randombytes_buf(32)
    const keyId = recordKeyId('abc', 1)
    const calls: Llamada[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      calls.push({
        url: String(input),
        method: init?.method ?? 'GET',
        body: init?.body ? JSON.parse(String(init.body)) : null,
      })
      const body = String(input).endsWith('/api/plantillas/7') ? { version: 2, definicion: DEFINICION } : {}
      return new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    })
    const nota = await crearBorrador('abc', { key, keyId }, 7, 'Transcripción completa', 'Resumen de Ana')
    const put = calls.find((c) => c.method === 'PUT')!
    expect(put.url).toBe(`/api/expedientes/abc/notas/${nota}`)
    const body = put.body as {
      rev: number
      sobre: string
      plantilla: number
      version_plantilla: number
    }
    expect([body.rev, body.plantilla, body.version_plantilla]).toEqual([1, 7, 2])
    expect(decryptNote(key, 'abc', nota, 1, body.sobre)).toMatchObject({
      campos: { subjetivo: 'Resumen de Ana' },
      transcripcion: 'Transcripción completa',
      ia: true,
    })
    expect(calls.some((c) => c.url.includes('/firmar'))).toBe(false)
    expect(await crearBorrador('abc', { key, keyId }, 7, 'Otra')).not.toBe(nota)
  })

  it('con el audio a guardar, lo sube cifrado como adjunto del borrador ya creado (fase 13f)', async () => {
    await ready
    vi.stubGlobal('document', { cookie: 'csrftoken=prueba' })
    vi.spyOn(keyring, 'current').mockReturnValue(newKeypair() as ReturnType<typeof keyring.current>)
    const key = sodium.randombytes_buf(32)
    const keyId = recordKeyId('abc', 1)
    const calls: { url: string; method: string; form?: FormData }[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      calls.push({ url: String(input), method: init?.method ?? 'GET', form: init?.body instanceof FormData ? init.body : undefined })
      const body = String(input).endsWith('/api/plantillas/7') ? { version: 2, definicion: DEFINICION } : {}
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    const audio = new File([new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 1, 2, 3])], 'sesion.webm')
    const nota = await crearBorrador('abc', { key, keyId }, 7, 'Transcripción', '', audio)
    const put = calls.findIndex((c) => c.method === 'PUT')
    const subida = calls.findIndex((c) => c.url === '/api/expedientes/abc/adjuntos?audio=1')
    expect(put).toBeGreaterThanOrEqual(0)
    expect(subida).toBeGreaterThan(put)
    expect(calls[subida].form?.get('nota')).toBe(nota)
  })

  it('la extensión del archivo sale del tipo', () => {
    expect([extension('audio/webm;codecs=opus'), extension('audio/x-wav'), extension('audio/mpeg'), extension('')]).toEqual(['webm', 'wav', 'mpeg', 'webm'])
  })
})
