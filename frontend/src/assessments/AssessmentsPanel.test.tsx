import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import vectors from '../../../spec/assessment-vectors.json'
import '../i18n'
import type { ResultContent } from '../records/client'
import { SessionApply } from './ApplyPage'
import { AssessmentsPanel } from './AssessmentsPanel'
import { EvolutionChart } from './EvolutionChart'
import type { ResultOut } from './types'

// libsodium no acepta los Uint8Array de jsdom (otro realm): aquí el "sobre" es JSON en base64.
// El cifrado real, con su contexto, se prueba en records/client.test.ts (entorno node).
vi.mock('../records/client', async (original) => ({
  ...(await original<typeof import('../records/client')>()),
  encryptResult: (_k: unknown, _id: unknown, _r: unknown, _u: unknown, data: ResultContent, o: { testId: number; testVersion: number }) => ({
    sobre: btoa(JSON.stringify(data)),
    prueba: o.testId,
    version_prueba: o.testVersion,
    con_alerta: data.alertas.length > 0,
  }),
  decryptResult: (_k: unknown, _r: unknown, _u: unknown, sobre: string) => JSON.parse(atob(sobre)) as ResultContent,
  openRemoteResult: (_k: unknown, _r: unknown, _u: unknown, sobre: string) => JSON.parse(atob(sobre)) as ResultContent,
  resultRecordKeyId: () => KEY_ID,
}))

const R = '00000000-0000-0000-0000-00000000000a'
const KEY = new Uint8Array(32)
const KEY_ID = 'rec:a:1'
const defs = vectors.definiciones as Record<string, unknown>
const TESTS = [
  { id: 1, clave: 'phq9', nombre: { es: 'PHQ-9 (depresión)' }, version: 1, activa: true },
  { id: 2, clave: 'pcl5', nombre: { es: 'PCL-5' }, version: 1, activa: true },
  { id: 3, clave: 'gad7', nombre: { es: 'GAD-7' }, version: 1, activa: false },
]

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

/** Servidor simulado: guarda lo que se aplica y lo devuelve en la lista. */
function serve(initial: ResultOut[] = []) {
  const stored: ResultOut[] = [...initial]
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = {}
    if (url.endsWith('/api/pruebas')) body = TESTS
    else if (url.endsWith('/api/pruebas/1/versiones/1')) body = { definicion: defs.phq9 }
    else if (url.endsWith('/api/pruebas/2/versiones/1')) body = { definicion: defs.pcl5 }
    else if (url.endsWith(`/api/expedientes/${R}/pruebas`)) body = stored
    else if (url.endsWith('/pruebas/links')) body = { activa: true, links: [] }
    else if (init?.method === 'POST') {
      const sent = JSON.parse(String(init.body))
      stored.push({ ...sent, uid: url.split('/').pop(), clave: 'phq9', origen: 'sesion', autor: 1, fecha: '2026-11-20T10:00:00Z' })
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  return stored
}

const wrap = (node: React.ReactNode) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>)

const result = (content: ResultContent, extra: Partial<ResultOut> = {}): ResultOut => ({
  uid: crypto.randomUUID(),
  prueba: 1,
  clave: 'phq9',
  version_prueba: 1,
  sobre: btoa(JSON.stringify(content)),
  con_alerta: content.alertas.length > 0,
  origen: 'sesion',
  autor: 1,
  fecha: '2026-11-20T10:00:00Z',
  ...extra,
})

describe('Pruebas en el expediente (solo lectura, fase 8d)', () => {
  it('no ofrece aplicar: muestra alerta, gráfica, tabla y el archivo de la prueba en papel', async () => {
    const answers = Object.fromEntries(Array.from({ length: 9 }, (_, i) => [`r${i + 1}`, 1]))
    serve([
      result({ respuestas: answers, puntajes: { total: { puntaje: 9, corte: 1 } }, alertas: ['r9'] }),
      result({ respuestas: {}, puntajes: {}, alertas: [] }, { origen: 'papel', adjunto: 'adj-1', fecha: '2026-11-22T10:00:00Z' }),
    ])
    wrap(<AssessmentsPanel uid={R} keys={new Map([[KEY_ID, KEY]])} adjuntos={[{ uid: 'adj-1', meta: 'x' }]} canWrite />)
    expect(await screen.findByText('Alerta: reactivo 9')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Aplicar' })).toBeNull()
    expect(screen.queryByLabelText('Prueba')).toBeNull()
    expect(screen.getByText('La gráfica aparece desde la segunda aplicación.')).toBeTruthy() // una sola aplicación
    const table = screen.getByRole('table')
    expect(within(table).getByText('9')).toBeTruthy()
    expect(within(table).getByText('Leve')).toBeTruthy()
    expect(screen.getByText(/en papel/)).toBeTruthy()
    expect(screen.getByRole('button', { name: /Descargar archivo/ })).toBeTruthy()
  })
})

describe('Aplicar desde la cita (SessionApply)', () => {
  const apply = (id: number) =>
    wrap(<SessionApply uid={R} latest={{ keyId: KEY_ID, key: KEY }} test={{ ...TESTS[id - 1], incluida: true }} cita="cita-1" onDone={() => {}} />)

  it('pide lo que falta, califica, cifra y liga el resultado a la cita', async () => {
    const stored = serve()
    apply(1)
    const groups = await screen.findAllByRole('radiogroup')
    expect(groups).toHaveLength(9)
    groups.slice(0, 8).forEach((g) => fireEvent.click(within(g).getByLabelText('Varios días')))
    fireEvent.click(screen.getByRole('button', { name: 'Guardar resultado' }))
    expect(await screen.findByText('Falta responder este reactivo.')).toBeTruthy()
    expect(stored).toHaveLength(0)

    fireEvent.click(within(groups[8]).getByLabelText('Varios días'))
    fireEvent.click(screen.getByRole('button', { name: 'Guardar resultado' }))
    await waitFor(() => expect(stored).toHaveLength(1))
    expect(stored[0].con_alerta).toBe(true)
    expect(stored[0].cita).toBe('cita-1')
    const opened = JSON.parse(atob(stored[0].sobre)) as ResultContent
    expect(opened.puntajes.total).toEqual({ puntaje: 9, corte: 1 })
    expect(opened.alertas).toEqual(['r9'])
  })

  it('muestra el aviso de licencia de la PCL-5', async () => {
    serve()
    apply(2)
    expect(await screen.findByRole('note')).toBeTruthy()
  })
})

describe('EvolutionChart', () => {
  it('una banda por punto de corte y una fila por aplicación', () => {
    const cuts = [
      { desde: 0, hasta: 4, etiqueta: 'Mínima' },
      { desde: 5, hasta: 27, etiqueta: 'Más' },
    ]
    const { container } = render(
      <EvolutionChart
        title="Total"
        cuts={cuts}
        points={[
          { fecha: '2026-11-01', puntaje: 3, corte: 0 },
          { fecha: '2026-11-15', puntaje: 12, corte: 1 },
        ]}
      />,
    )
    expect(container.querySelectorAll('rect.banda')).toHaveLength(2)
    expect(container.querySelectorAll('circle.punto')).toHaveLength(2)
    expect(screen.getAllByRole('row')).toHaveLength(3)
  })

  it('con una sola aplicación no dibuja una «gráfica» de un punto: lo dice y deja la tabla', () => {
    const { container } = render(
      <EvolutionChart title="Total" cuts={[{ desde: 0, hasta: 27, etiqueta: 'Todo' }]} points={[{ fecha: '2026-11-01', puntaje: 3, corte: 0 }]} />,
    )
    expect(container.querySelector('svg')).toBeNull()
    expect(screen.getByText('La gráfica aparece desde la segunda aplicación.')).toBeTruthy()
    expect(screen.getAllByRole('row')).toHaveLength(2)
  })
})
