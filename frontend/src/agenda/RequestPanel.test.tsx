import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { Avisos } from '../ui/RegionAvisos'
import type { BookingRequest } from './data'
import { RequestPanel } from './RequestPanel'

const REQ: BookingRequest = {
  uid: 'r1',
  folio: 'ABCD2345',
  terapeuta: 1,
  tipo: 1,
  inicio: '2026-12-07T16:00:00Z',
  fin: '2026-12-07T16:50:00Z',
  creada: '2026-11-25T10:00:00Z',
  contacto: { nombres: 'Lucía', apellidos: 'Ruiz', email: 'lucia@example.com', telefono: '5512345678' },
}
const TYPE = { id: 1, nombre: 'Sesión', duracion: 50, precio: '800', moneda: 'MXN', color: '#000000', modalidad: 'en_linea' as const, activo: true, prueba: null, reservable: true }

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

/** `clash`: la primera aprobación choca (409), como si alguien ocupara el hueco antes. */
function serve(clash: boolean) {
  const calls: { url: string; method: string; body: unknown }[] = []
  let approvals = 0
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null })
    let status = 200
    let body: unknown = []
    if (url.includes('/api/pacientes') && method === 'POST') body = { id: 42, nombres: 'Lucía', apellidos: 'Ruiz' }
    else if (url.endsWith('/aprobar')) {
      approvals += 1
      if (clash && approvals === 1) [status, body] = [409, { code: 'terapeuta', detail: 'El terapeuta ya tiene una cita a esa hora.' }]
      else body = {}
    } else if (url.includes('/api/auth/csrf')) body = {}
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  const done = vi.fn()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <Avisos />
      <RequestPanel request={REQ} type={TYPE} therapist={undefined} locations={[]} timeZone="America/Mexico_City" onDone={done} />
    </QueryClientProvider>,
  )
  return { calls, done }
}

describe('Solicitud de la página pública', () => {
  it('da de alta al paciente con sus datos y aprueba la cita sin sala si es en línea', async () => {
    const { calls, done } = serve(false)
    fireEvent.click(await screen.findByRole('button', { name: 'Aprobar y confirmar' }))
    await waitFor(() => expect(done).toHaveBeenCalled())
    const created = calls.find((c) => c.method === 'POST' && c.url.endsWith('/api/pacientes'))
    expect(created?.body).toEqual(REQ.contacto)
    expect(calls.find((c) => c.url.endsWith('/r1/aprobar'))?.body).toEqual({ paciente: 42, sala: null })
  })

  it('si la cita choca, reintentar no da de alta al paciente otra vez', async () => {
    const { calls, done } = serve(true)
    fireEvent.click(await screen.findByRole('button', { name: 'Aprobar y confirmar' }))
    expect(await screen.findByText('El terapeuta ya tiene una cita a esa hora.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Aprobar y confirmar' }))
    await waitFor(() => expect(done).toHaveBeenCalled())
    expect(calls.filter((c) => c.method === 'POST' && c.url.endsWith('/api/pacientes'))).toHaveLength(1)
  })
})
