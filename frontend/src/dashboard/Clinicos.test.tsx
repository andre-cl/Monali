import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { ready } from '../crypto/envelope'
import { b64e, buildUserBundle, randomKey } from '../crypto/keys'
import { keyring } from '../crypto/keyring'
import { signPublic } from '../crypto/signing'
import '../i18n'
import {
  encryptResult,
  encryptSection,
  grantFor,
  recordKeyId,
  remoteKeyId,
  remoteKeypair,
  sealRemoteResult,
  type ResultContent,
} from '../records/client'
import { WidgetClinico } from './Clinicos'

// jsdom: TextEncoder da el Uint8Array de Node y libsodium exige el de la ventana. Va antes de
// importar nada, porque los módulos de cripto crean su TextEncoder al cargarse.
vi.hoisted(() => {
  const Base = globalThis.TextEncoder
  globalThis.TextEncoder = class extends Base {
    encode(input?: string) {
      return new Uint8Array(super.encode(input))
    }
  } as typeof TextEncoder
})

// Sobres de verdad (libsodium), no simulados: lo que este widget recibe es lo mismo que manda
// /api/panel/clinico. Prueba que abre las entregas, descifra y omite lo que no abre.

const YO = 7
const PASSWORD = 'una frase larga para las pruebas 2026'
const F32 = { codigo: 'F32.1', descripcion: 'Episodio depresivo moderado' }
const F41 = { codigo: 'F41.1', descripcion: 'Ansiedad generalizada' }
const uid = (n: number) => `3f1c2a4e-0000-4000-8000-00000000000${n}`
const phq9 = (total: number): ResultContent => ({ respuestas: {}, puntajes: { total: { puntaje: total, corte: 10 } }, alertas: [] })
const resultado = (n: number, sobre: string, fecha: string, origen: 'sesion' | 'remota') => ({
  uid: uid(n), prueba: 1, clave: 'phq9', version_prueba: 1, sobre, con_alerta: false, origen, autor: YO, fecha,
})

let expedientes: unknown[]

/** Un expediente con su llave; `entrega: false` simula una llave rotada que no me entregaron. */
function expediente(n: number, dx: object[], resultados: (key: Uint8Array, kid: string, r: string) => object[], entrega = true) {
  const me = keyring.current()!
  const key = randomKey()
  const r = uid(n)
  const kid = recordKeyId(r, 1)
  const g = grantFor(key, kid, YO, me.publicKey, me.privateKey)
  return {
    uid: r,
    llaves: entrega ? [{ key_id: kid, sobre: g.sobre, firma: g.firma, firmado_por: YO, firmante_publica: b64e(signPublic(me.privateKey)), version: 1 }] : [],
    diagnosticos: encryptSection(key, kid, r, 'diagnosticos', 1, { diagnosticos: dx, texto: '' }),
    resultados: resultados(key, kid, r),
  }
}

beforeAll(async () => {
  await ready
  const { bundle: b } = buildUserBundle(PASSWORD, 1, 8192)
  keyring.unlockWithPassword(PASSWORD, {
    usuario: YO, publica: b.publica, firma_publica: b.firma_publica, publica_firma: b.publica_firma,
    firma_servidor: b.firma_publica, cifrado: 'standard', privada: b.privada, recuperacion: b.recuperacion, kdf: b.kdf, organizacion: null,
  })
  expedientes = [
    // En sesión, octubre: total 12.
    expediente(1, [F32, F41], (key, kid, r) => [resultado(4, encryptResult(key, kid, r, uid(4), phq9(12), { testId: 1, testVersion: 1 }).sobre, '2026-10-10T17:00:00Z', 'sesion')]),
    // Por link (sellado a la pública derivada de la llave), noviembre: total 6.
    expediente(2, [F32], (key, kid, r) => {
      const link = uid(5)
      const s = sealRemoteResult(remoteKeypair(key, link).publicKey, remoteKeyId(kid, link), r, uid(6), phq9(6))
      return [resultado(6, s.sobre, '2026-11-12T17:00:00Z', 'remota')]
    }),
    // Sin entrega: ni su diagnóstico ni su 27 cuentan.
    expediente(3, [F41], (key, kid, r) => [resultado(7, encryptResult(key, kid, r, uid(7), phq9(27), { testId: 1, testVersion: 1 }).sobre, '2026-11-20T17:00:00Z', 'sesion')], false),
  ]
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    let out: unknown = {}
    // En dos páginas: las cuentas de abajo solo cuadran si el widget pide la segunda.
    if (url.endsWith('/api/panel/clinico?despues=0')) out = { expedientes: expedientes.slice(0, 1), siguiente: 1 }
    else if (url.endsWith('/api/panel/clinico?despues=1')) out = { expedientes: expedientes.slice(1), siguiente: null }
    else if (url.endsWith('/api/pruebas/1/versiones/1')) {
      out = { definicion: { clave: 'phq9', nombre: { es: 'PHQ-9', en: 'PHQ-9' }, reactivos: [], escalas: [{ id: 'total', nombre: { es: 'Total', en: 'Total' } }] } }
    }
    return new Response(JSON.stringify(out), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
})

afterEach(cleanup)
afterAll(() => {
  keyring.lock()
  vi.restoreAllMocks()
})

const monta = (id: string) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <WidgetClinico id={id} />
    </QueryClientProvider>,
  )

const celdas = async (tabla: string) => {
  fireEvent.click(await screen.findByRole('button', { name: `Opciones de la gráfica ${tabla}` }))
  fireEvent.click(await screen.findByRole('menuitem', { name: 'Ver tabla' }))
  return within(await screen.findByRole('region', { name: `Tabla de ${tabla}` }))
    .getAllByRole('row')
    .slice(1)
    .map((fila) => [...fila.querySelectorAll('td, th')].map((c) => c.textContent))
}

describe('widgets clínicos con sobres reales', () => {
  it('diagnósticos: cuenta los expedientes que abre y omite el que no tiene entrega', async () => {
    monta('diagnosticos_frecuentes')
    expect(await celdas('Diagnósticos más frecuentes')).toEqual([
      ['F32.1 Episodio depresivo moderado', '2'],
      ['F41.1 Ansiedad generalizada', '1'],
    ])
  })

  it('evolución: descifra el resultado en sesión y el remoto, y promedia por mes', async () => {
    monta('evolucion_pruebas')
    const filas = await celdas('PHQ-9 · Total')
    expect(filas.map((f) => f[1])).toEqual(['12', '6'])
  })

  it('evolución: el buscador filtra las pruebas y vacío muestra todas', async () => {
    monta('evolucion_pruebas')
    const buscar = await screen.findByRole('searchbox', { name: 'Buscar prueba' })
    expect(await screen.findByRole('img', { name: 'PHQ-9 · Total' })).toBeTruthy()
    fireEvent.change(buscar, { target: { value: 'gad' } })
    expect(screen.queryByRole('img', { name: 'PHQ-9 · Total' })).toBeNull()
    expect(screen.getByText('Ninguna prueba coincide con la búsqueda.')).toBeTruthy()
    fireEvent.change(buscar, { target: { value: 'phq' } })
    expect(screen.getByRole('img', { name: 'PHQ-9 · Total' })).toBeTruthy()
    fireEvent.change(buscar, { target: { value: '' } })
    expect(screen.getByRole('img', { name: 'PHQ-9 · Total' })).toBeTruthy()
  })
})
