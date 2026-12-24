import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { Gastos } from './Gastos'
import type { GastoOut } from './finanzas'

const RENTA: GastoOut = {
  uid: 'g1',
  concepto: 'Renta del consultorio',
  categoria: 'renta',
  monto: '8000.00',
  fecha: '2026-01-05',
  terapeuta: null,
  sala: null,
  mensual: true,
  hasta: null,
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

/** Sesión con `rol`; enero de 2026 tiene la renta. */
function serve(rol: string) {
  const calls: { url: string; method: string; body: unknown }[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null })
    let body: unknown = {}
    if (url.endsWith('/api/auth/me')) {
      body = { email: 'x@ejemplo.mx', nombre: 'Mariana Sintética', cedula: '1234567', rol, organizacion: { id: 1, nombre: 'Consultorio', modo: 'multi' }, requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: false, bloqueo_minutos: 0, factores: [] }
    } else if (url.includes('/api/finanzas/resumen')) {
      body = { moneda: 'MXN', ingresos: { cobrados: '12000.00', pendientes: '800.00' }, gastos: '8000.00', utilidad: '4000.00' }
    } else if (url.includes('/api/finanzas/gastos') && method === 'GET') {
      body = { moneda: 'MXN', gastos: [RENTA] }
    } else if (url.endsWith('/api/org/consultorios') || url.endsWith('/api/agenda/terapeutas')) {
      body = []
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const ver = (desde: string, hasta: string) => (
    <QueryClientProvider client={client}>
      <Gastos desde={desde} hasta={hasta} />
    </QueryClientProvider>
  )
  const { rerender } = render(ver('2026-01-01', '2026-02-01'))
  return { calls, cambiarRango: (desde: string, hasta: string) => rerender(ver(desde, hasta)) }
}

describe('Gastos del periodo', () => {
  it('muestra los gastos del periodo que recibe y vuelve a pedir al cambiarlo', async () => {
    const { calls, cambiarRango } = serve('admin')
    expect(await screen.findByText('Renta del consultorio')).toBeTruthy()
    expect(screen.getByText('$8,000.00')).toBeTruthy()
    const pedidos = () => calls.filter((c) => c.url.includes('/gastos')).map((c) => c.url)
    expect(pedidos()[0]).toMatch(/desde=2026-01-01&hasta=2026-02-01$/)
    cambiarRango('2025-12-08', '2025-12-15')
    await waitFor(() => expect(pedidos()).toHaveLength(2))
    expect(pedidos()[1]).toMatch(/desde=2025-12-08&hasta=2025-12-15$/)
  })

  it('el terapeuta registra un gasto sin elegir sala ni terapeuta', async () => {
    const { calls } = serve('terapeuta')
    fireEvent.click(await screen.findByRole('button', { name: 'Nuevo gasto' }))
    expect(screen.queryByLabelText('Sala')).toBeNull()
    expect(screen.queryByLabelText('Terapeuta')).toBeNull()
    fireEvent.change(screen.getByLabelText('Concepto'), { target: { value: 'Papelería' } })
    fireEvent.change(screen.getByLabelText('Categoría'), { target: { value: 'material' } })
    fireEvent.change(screen.getByLabelText('Monto'), { target: { value: '350' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar gasto' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.url).toMatch(/\/api\/finanzas\/gastos$/)
    expect(post?.body).toEqual(
      expect.objectContaining({ concepto: 'Papelería', categoria: 'material', monto: '350', mensual: false, hasta: null }),
    )
  })

  it('el admin edita y solo manda lo que cambió', async () => {
    const { calls } = serve('admin')
    fireEvent.click(await screen.findByRole('button', { name: 'Editar Renta del consultorio' }))
    expect(screen.getByLabelText('Sala')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Monto'), { target: { value: '8500.00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar gasto' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    const patch = calls.find((c) => c.method === 'PATCH')
    expect(patch?.url).toMatch(/\/api\/finanzas\/gastos\/g1$/)
    expect(patch?.body).toEqual({ monto: '8500.00' })
  })

  it('borrar pide confirmar', async () => {
    const { calls } = serve('admin')
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar Renta del consultorio' }))
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Sí, borrar' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE' && c.url.endsWith('/gastos/g1'))).toBe(true))
  })

  it('el auditor solo lee', async () => {
    serve('auditor')
    expect(await screen.findByText('Renta del consultorio')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Nuevo gasto' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Editar/ })).toBeNull()
  })

  it('la recepcionista no pide finanzas', async () => {
    const { calls } = serve('recepcionista')
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/api/auth/me'))).toBe(true))
    expect(await screen.findByText('Las finanzas no están disponibles para tu rol.')).toBeTruthy()
    expect(calls.some((c) => c.url.includes('/api/finanzas'))).toBe(false)
  })
})
