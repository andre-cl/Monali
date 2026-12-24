// @vitest-environment node
import { beforeAll, describe, expect, it, vi } from 'vitest'

const llamadas: [string, unknown][] = []
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  csrfToken: async () => 'token',
  api: async (path: string, opts?: { body?: unknown }) => {
    llamadas.push([path, opts?.body])
    return { uid: 'imp-1' }
  },
}))

import { openSealed, ready } from '../crypto/envelope'
import { b64d, b64e, newKeypair, randomKey } from '../crypto/keys'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es-MX.json'
import { recordKeyId } from '../records/client'
import { adjuntosDe, importar, leer, llaves, type ExpPaquete } from './importar'
import { cifrarPaquete, PaqueteError } from './paquete'

const UID = '3f1c2a4e-0000-4000-8000-000000000001'
const KDF = { ops: 1, mem: 8192 }
const FRASE = 'una frase larga para el paquete 2026'
let v1: Uint8Array
let v2: Uint8Array
let exp: ExpPaquete

beforeAll(async () => {
  await ready
  v1 = randomKey()
  v2 = randomKey()
  exp = {
    uid: UID,
    llaves_abiertas: { [recordKeyId(UID, 2)]: b64e(v2), [recordKeyId(UID, 1)]: b64e(v1) },
    notas: [{ uid: 'n1' }],
    adjuntos: [
      { uid: 'a1', nota: null },
      { uid: 'a2', nota: 'n1' },
      { uid: 'a3', nota: 'borrador-ajeno' },
    ],
  } as unknown as ExpPaquete
})

describe('importar', () => {
  it('vuelve a envolver cada versión con el mismo key_id, en orden', () => {
    const yo = { userId: 9, ...newKeypair() }
    const out = llaves(exp, yo, null)
    expect(out.map((l) => l.version)).toEqual([1, 2])
    const abierta = openSealed(yo.publicKey, yo.privateKey, b64d(out[1].entregas['9']))
    expect(abierta).toEqual(v2)
    expect(out[0].copia_org).toBeNull()
    expect(Object.keys(out[0].firmas)).toEqual(['9'])
  })

  it('no sube los adjuntos de borradores que no vienen en el paquete', () => {
    expect(adjuntosDe(exp).map((a) => a.uid)).toEqual(['a1', 'a2'])
  })

  it('lee el paquete y rechaza una frase incorrecta', () => {
    const capa = new TextEncoder().encode(JSON.stringify({ pacientes: [] }))
    const blob = cifrarPaquete(
      [
        ['capa-a.json', capa],
        [`expedientes/${UID}.json`, new TextEncoder().encode(JSON.stringify(exp))],
        ['adjuntos/a1', new Uint8Array([1, 2, 3])],
      ],
      {},
      FRASE,
      KDF,
    )
    return blob.arrayBuffer().then((buf) => {
      const bytes = new Uint8Array(buf)
      const a = leer(bytes, FRASE)
      expect(a.expedientes.map((e) => e.uid)).toEqual([UID])
      expect(a.adjuntos.get('a1')).toEqual(new Uint8Array([1, 2, 3]))
      expect(() => leer(bytes, 'otra frase')).toThrow(PaqueteError)
    })
  })

  it('las llaves abiertas nunca salen del navegador', async () => {
    const puts: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => (puts.push(String(input)), new Response('{}')))
    const yo = { userId: 9, ...newKeypair() }
    const conLlaves = { ...exp, llaves: [{ sobre: 'de-la-otra-instancia' }] } as unknown as ExpPaquete
    const sinLlaves = { ...exp, uid: 'sin', llaves_abiertas: {} } as unknown as ExpPaquete
    const capaA = { pacientes: [], citas: [], pagos: [], gastos: [], tipos: [] }
    const adjuntos = new Map([['a1', new Uint8Array([1])], ['a2', new Uint8Array([2])]])
    const r = await importar({ manifest: {} as never, capaA, expedientes: [conLlaves, sinLlaves], adjuntos }, yo, null, () => {})
    expect(r.sinLlave).toBe(1)
    expect(puts).toEqual([`/api/importaciones/imp-1/adjuntos/${UID}/a1`, `/api/importaciones/imp-1/adjuntos/${UID}/a2`])
    expect(llamadas.map(([p]) => p)).toEqual(['/api/importaciones', '/api/importaciones/imp-1/expedientes', '/api/importaciones/imp-1/terminar'])
    const enviado = JSON.stringify(llamadas)
    expect(enviado).not.toContain(b64e(v1))
    expect(enviado).not.toContain(b64e(v2))
    expect(enviado).not.toContain('de-la-otra-instancia')
    expect(llamadas[0][1]).toMatchObject({ conteos: { expedientes: 1 } })
  })

  it('cada error tiene su mensaje en los dos idiomas', () => {
    for (const code of ['formato', 'version', 'frase', 'alterado', 'no_vacia', 'otro'] as const) {
      expect(es.importar.error[code]).toBeTruthy()
      expect(en.importar.error[code]).toBeTruthy()
    }
  })
})
