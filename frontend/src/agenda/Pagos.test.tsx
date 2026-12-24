import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { FormPago, PagosCita } from './Pagos'
import type { PagoOut } from './pagos'

const PAGO: PagoOut = { uid: 'p1', numero: 1, monto: '300.00', tipo: 'anticipo', metodo: 'efectivo', pagado: '2026-11-26T12:00:00Z', anulado: false }

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

/** Sesión con `rol`; la cita tiene un anticipo de 300 de un precio de 800. */
function serve(rol: string, pagos: PagoOut[] = [PAGO], saldo = '500.00', ui?: React.ReactNode) {
  const calls: { url: string; method: string; body: unknown }[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null })
    let body: unknown = {}
    if (url.endsWith('/api/auth/me')) {
      body = { email: 'x@ejemplo.mx', nombre: 'Mariana Sintética', cedula: '1234567', rol, organizacion: { id: 1, nombre: 'Consultorio', modo: 'single' }, requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: false, bloqueo_minutos: 0, factores: [] }
    } else if (url.endsWith('/pagos') && method === 'GET') {
      body = { precio: '800.00', pagado: '300.00', saldo, moneda: 'MXN', pagos }
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      {ui ?? <PagosCita cita="c1" cancelada={false} />}
    </QueryClientProvider>,
  )
  return { calls }
}

describe('Anticipos y pagos de la cita', () => {
  it('muestra el saldo y cada pago', async () => {
    serve('terapeuta')
    expect(await screen.findByText('$500.00')).toBeTruthy()
    expect(screen.getByText(/Recibo 1 · Anticipo · \$300.00 · Efectivo/)).toBeTruthy()
  })

  it('fase 15b: plegado si está pagada; abierto si queda saldo', async () => {
    serve('terapeuta', [PAGO], '0.00')
    const pagada = await screen.findByText(/^Pagos · Saldo: \$0.00/)
    expect(pagada.closest('details')?.open).toBe(false)
    cleanup()
    serve('terapeuta')
    const debe = await screen.findByText(/^Pagos · Saldo: \$500.00/)
    await waitFor(() => expect(debe.closest('details')?.open).toBe(true))
  })

  it('no aparece para el auditor ni pide pagos', async () => {
    const { calls } = serve('auditor')
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/api/auth/me'))).toBe(true))
    expect(screen.queryByText(/^Pagos/)).toBeNull()
    expect(calls.some((c) => c.url.includes('/pagos'))).toBe(false)
  })

  it('el formulario se esconde tras el botón «Registrar pago»', async () => {
    const onRegistrar = vi.fn()
    serve('recepcionista', [PAGO], '500.00', <PagosCita cita="c1" cancelada={false} onRegistrar={onRegistrar} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Registrar pago' }))
    expect(onRegistrar).toHaveBeenCalled()
    expect(screen.queryByLabelText('Monto')).toBeNull()
  })

  it('registra un anticipo con monto, tipo y método, y vuelve', async () => {
    const onDone = vi.fn()
    const { calls } = serve('recepcionista', [PAGO], '500.00', <FormPago cita="c1" onDone={onDone} />)
    expect(await screen.findByText('$500.00')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Monto'), { target: { value: '300' } })
    fireEvent.click(screen.getByRole('button', { name: 'Registrar pago' }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
    const post = calls.find((c) => c.method === 'POST')
    expect(post?.url).toMatch(/\/api\/agenda\/citas\/c1\/pagos$/)
    expect(post?.body).toEqual({ monto: '300', tipo: 'anticipo', metodo: 'efectivo' })
  })

  it('«Volver» regresa sin registrar', async () => {
    const onDone = vi.fn()
    const { calls } = serve('recepcionista', [PAGO], '500.00', <FormPago cita="c1" onDone={onDone} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Volver' }))
    expect(onDone).toHaveBeenCalled()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('solo el admin puede anular, y pide confirmar', async () => {
    serve('terapeuta')
    await screen.findByText('$500.00')
    expect(screen.queryByRole('button', { name: 'Anular' })).toBeNull()
    cleanup()
    serve('admin')
    fireEvent.click(await screen.findByRole('button', { name: 'Anular' }))
    expect(screen.getByRole('button', { name: 'Sí, anular' })).toBeTruthy()
  })
})
