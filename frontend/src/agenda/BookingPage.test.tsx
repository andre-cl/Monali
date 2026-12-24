import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { BookingPage } from './BookingPage'

const PAGE = {
  nombre: 'Consultorio Prueba',
  zona_horaria: 'America/Mexico_City',
  cancelacion_horas: 24,
  altcha: false,
  reservas_hasta: '2027-01-15',
  tipos: [{ id: 1, nombre: 'Sesión', duracion: 50, modalidad: 'presencial', precio: '0', moneda: 'MXN' }],
  terapeutas: [{ id: 7, nombre: 'Dra. Prueba' }],
}
// 7 de diciembre a las 10:00 y 11:00 en la Ciudad de México; el 8 no tiene horarios.
const SLOTS = ['2026-12-07T16:00:00Z', '2026-12-07T17:00:00Z']

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-01T18:00:00Z'))
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

function serve() {
  const calls: { url: string; body: unknown }[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null })
    let body: unknown = PAGE
    if (url.includes('/huecos')) body = url.includes('desde=2026-12-01') ? SLOTS : []
    else if (url.endsWith('/solicitudes')) body = { folio: 'ABCD2345', codigo: '123456' }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/mi-consultorio']}>
        <Routes>
          <Route path="/r/:slug" element={<BookingPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return calls
}

const day = (n: number) => screen.findByRole('button', { name: new RegExp(`\\b${n} de diciembre`) }) as Promise<HTMLButtonElement>
/** El 7 se habilita cuando llegan los horarios del mes. */
async function ready() {
  const seventh = await day(7)
  await waitFor(() => expect(seventh.disabled).toBe(false))
  return seventh
}

describe('Reserva en línea por pasos', () => {
  it('pide el mes completo y solo deja elegir los días con horarios', async () => {
    const calls = serve()
    await ready()
    expect((await day(8)).disabled).toBe(true)
    expect(calls.some((c) => c.url.includes('desde=2026-12-01&hasta=2026-12-31'))).toBe(true)
  })

  it('no deja pasar del mes donde termina la ventana de reserva', async () => {
    serve()
    await ready()
    const next = screen.getByRole('button', { name: 'Mes siguiente' }) as HTMLButtonElement
    expect(next.disabled).toBe(false)
    fireEvent.click(next)
    await screen.findByText(/enero/)
    expect(next.disabled).toBe(true)
  })

  it('al elegir el día se va el calendario y quedan sus horarios; se puede regresar', async () => {
    serve()
    fireEvent.click(await ready())
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getByRole('button', { name: /^10:00/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: /^11:00/ })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar fecha' }))
    expect(await screen.findByRole('table')).toBeTruthy()
  })

  it('horario, datos, resumen y confirmación', async () => {
    const calls = serve()
    fireEvent.click(await ready())
    const yaPedi = { name: /Ya pediste cita/ }
    expect(screen.getByRole('link', yaPedi)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /^11:00/ }))
    expect(screen.queryByRole('link', yaPedi)).toBeNull()
    fireEvent.change(screen.getByLabelText('Nombres'), { target: { value: 'Iris' } })
    fireEvent.change(screen.getByLabelText('Apellidos'), { target: { value: 'Salas' } })
    fireEvent.change(screen.getByLabelText('Correo'), { target: { value: 'iris@example.com' } })
    fireEvent.change(screen.getByLabelText('Teléfono'), { target: { value: '5512345678' } })
    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }))
    expect(await screen.findByText('Iris Salas')).toBeTruthy()
    expect(screen.getByText(/11:00/)).toBeTruthy()
    expect(screen.getByText('Sesión (Presencial) – 50 min')).toBeTruthy()
    expect(calls.some((c) => c.url.endsWith('/solicitudes'))).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar y pedir cita' }))
    expect(await screen.findByText('ABCD2345')).toBeTruthy()
    expect(calls.find((c) => c.url.endsWith('/solicitudes'))?.body).toMatchObject({ inicio: SLOTS[1], terapeuta: 7, tipo: 1, nombres: 'Iris' })
  })
})
