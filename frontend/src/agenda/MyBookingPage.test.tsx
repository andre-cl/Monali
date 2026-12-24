import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { Avisos } from '../ui/RegionAvisos'
import { MyBookingPage } from './MyBookingPage'

const BOOKING = {
  folio: 'ABCD2345',
  estado: 'aprobada',
  tipo: 'Sesión',
  tipo_id: 1,
  terapeuta: 'Dra. Prueba',
  terapeuta_id: 7,
  inicio: '2026-12-07T16:00:00Z',
  fin: '2026-12-07T16:50:00Z',
  confirmada: false,
  se_puede_cambiar: true,
  cancelacion_horas: 24,
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function serve(booking: object = BOOKING) {
  const calls: { url: string; body: unknown }[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null })
    let body: unknown = {}
    if (url.endsWith('/api/public/v1/mi-consultorio')) body = { zona_horaria: 'America/Mexico_City', reservas_hasta: '2027-03-01' }
    else if (url.includes('/citas/')) body = url.endsWith('/confirmar') ? { ...booking, confirmada: true } : url.endsWith('/cancelar') ? { ...booking, estado: 'cancelada', se_puede_cambiar: false } : booking
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Avisos />
      <MemoryRouter initialEntries={['/r/mi-consultorio/cita']}>
        <Routes>
          <Route path="/r/:slug/cita" element={<MyBookingPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return calls
}

async function lookUp() {
  fireEvent.change(screen.getByLabelText('Folio'), { target: { value: ' abcd2345 ' } })
  fireEvent.change(screen.getByLabelText('Código'), { target: { value: '123456' } })
  fireEvent.click(screen.getByRole('button', { name: 'Ver mi cita' }))
  await screen.findByText('Confirmada por el consultorio')
}

describe('Mi cita (folio y código)', () => {
  it('manda el código en el cuerpo, no en la URL, y confirma la asistencia', async () => {
    const calls = serve()
    await lookUp()
    const seen = calls.find((c) => c.url.includes('/citas/'))
    expect(seen?.url).toBe('/api/public/v1/mi-consultorio/citas/abcd2345')
    expect(seen?.body).toEqual({ codigo: '123456' })
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar que asistiré' }))
    expect(await screen.findByText('Confirmaste que asistirás.')).toBeTruthy()
  })

  it('cancelar pide un segundo clic', async () => {
    const calls = serve()
    await lookUp()
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar cita' }))
    expect(calls.some((c) => c.url.endsWith('/cancelar'))).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Sí, cancelar mi cita' }))
    expect(await screen.findByText('Tu cita quedó cancelada.')).toBeTruthy()
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Cambiar horario' })).toBeNull())
  })

  it('pasada la política, no ofrece cancelar ni cambiar', async () => {
    serve({ ...BOOKING, se_puede_cambiar: false })
    await lookUp()
    expect(screen.getByText(/llama al consultorio/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Cancelar cita' })).toBeNull()
  })
})
