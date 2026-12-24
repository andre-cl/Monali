import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import type { BookingNotice, BookingRequest, ShareNotice } from '../agenda/data'
import { BookingBell } from './BookingBell'

const request = (uid: string, nombres: string, inicio: string): BookingRequest => ({
  uid,
  folio: 'ABCD2345',
  terapeuta: 1,
  tipo: 1,
  inicio,
  fin: inicio,
  creada: '2026-11-25T10:00:00Z',
  contacto: { nombres, apellidos: 'Ruiz', email: 'x@example.com', telefono: '5512345678' },
})

const CANCELO: BookingNotice = {
  uid: 'a1',
  tipo: 'cancelo',
  nombre: 'Ana López',
  antes: '2026-12-10T16:00:00Z',
  despues: null,
  cita: 'c1',
  creado: '2026-12-09T10:00:00Z',
}
const REPROGRAMO: BookingNotice = {
  uid: 'a2',
  tipo: 'reprogramo',
  nombre: 'Mario Pérez',
  antes: '2026-12-10T18:00:00Z',
  despues: '2026-12-11T17:00:00Z',
  cita: 'c2',
  creado: '2026-12-09T11:00:00Z',
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function Where() {
  const l = useLocation()
  return <p data-testid="ruta">{l.pathname + l.search}</p>
}

function serve(requests: BookingRequest[], notices: BookingNotice[] | 'falla' = [], shares: ShareNotice[] = []) {
  const posts: string[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    if (init?.method === 'POST') posts.push(url)
    if (notices === 'falla' && url.includes('/api/agenda/avisos')) return new Response('{}', { status: 500 })
    // Lo que pide la ventana de la solicitud: sin pacientes parecidos, sin consultorios.
    const extra = ['/api/org/consultorios', '/api/agenda/tipos', '/api/agenda/terapeutas', '/api/pacientes'].some((p) => url.includes(p))
    const body = extra
      ? []
      : url.includes('/api/expedientes/avisos')
      ? init?.method === 'POST' ? {} : shares
      : url.includes('/api/org')
      ? { zona_horaria: 'America/Mexico_City' }
      : url.includes('/api/agenda/avisos')
        ? init?.method === 'POST' ? {} : notices
        : url.includes('/api/auth/csrf') ? {} : requests
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<BookingBell />} />
          <Route path="/agenda" element={<Where />} />
          <Route path="/pacientes/:id" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return posts
}

describe('Campana de reservaciones en línea', () => {
  it('cuenta las pendientes y abre la solicitud ahí mismo, sin ir a la agenda', async () => {
    // 01:00 UTC del 8 es el 7 en la Ciudad de México: el día sale de la zona de la clínica.
    serve([request('r1', 'Lucía', '2026-12-08T01:00:00Z'), request('r2', 'Mario', '2026-12-09T16:00:00Z')])
    const bell = await screen.findByRole('button', { name: '2 avisos de la agenda' })
    expect(bell.textContent).toContain('2')
    fireEvent.click(bell)
    fireEvent.click(await screen.findByRole('menuitem', { name: /Lucía Ruiz/ }))
    expect((await screen.findByRole('dialog')).textContent).toContain('Lucía Ruiz')
    expect(screen.queryByTestId('ruta')).toBeNull()
  })

  it('suma las cancelaciones y los cambios del paciente, con su hora', async () => {
    serve([request('r1', 'Lucía', '2026-12-08T16:00:00Z')], [CANCELO, REPROGRAMO])
    fireEvent.click(await screen.findByRole('button', { name: '3 avisos de la agenda' }))
    const cancelled = await screen.findByRole('menuitem', { name: /Ana López canceló/ })
    expect(cancelled.textContent).toContain('10:00')
    const moved = screen.getByRole('menuitem', { name: /Mario Pérez cambió su cita/ })
    // De las 12:00 del 10 a las 11:00 del 11, en la hora de la clínica.
    expect(moved.textContent).toMatch(/12:00.*11:00/)
  })

  it('al abrir un aviso lo marca como visto y lleva a la cita', async () => {
    const posts = serve([], [REPROGRAMO])
    fireEvent.click(await screen.findByRole('button', { name: '1 aviso de la agenda' }))
    fireEvent.click(await screen.findByRole('menuitem', { name: /Mario Pérez/ }))
    expect((await screen.findByTestId('ruta')).textContent).toBe('/agenda?fecha=2026-12-11&cita=c2')
    await waitFor(() => expect(posts.some((u) => u.endsWith('/api/agenda/avisos/a2/visto'))).toBe(true))
  })

  it('un expediente que me compartieron: se cuenta, se marca visto y lleva a la ficha', async () => {
    const shared: ShareNotice = {
      uid: 's1',
      expediente: 'e1',
      paciente: 7,
      pacientes: ['Ana Prueba', 'Beto Prueba'],
      de: 'Dra. Ruiz',
      creado: '2026-12-09T12:00:00Z',
    }
    const posts = serve([], [], [shared])
    fireEvent.click(await screen.findByRole('button', { name: '1 aviso de la agenda' }))
    fireEvent.click(await screen.findByRole('menuitem', { name: /Ana Prueba, Beto Prueba.*Dra\. Ruiz/ }))
    expect((await screen.findByTestId('ruta')).textContent).toBe('/pacientes/7')
    await waitFor(() => expect(posts.some((u) => u.endsWith('/api/expedientes/avisos/s1/visto'))).toBe(true))
  })

  it('una solicitud cancelada sin cita lleva al día que tenía', async () => {
    serve([], [{ ...CANCELO, cita: null }])
    fireEvent.click(await screen.findByRole('button', { name: '1 aviso de la agenda' }))
    fireEvent.click(await screen.findByRole('menuitem', { name: /Ana López/ }))
    expect((await screen.findByTestId('ruta')).textContent).toBe('/agenda?fecha=2026-12-10')
  })

  it('también aparece en el celular: ahí se aprueban las solicitudes', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }))
    serve([request('r1', 'Lucía', '2026-12-08T16:00:00Z')])
    expect(await screen.findByRole('button', { name: '1 aviso de la agenda' })).toBeTruthy()
  })

  it('si fallan los avisos, igual muestra las reservaciones por confirmar', async () => {
    serve([request('r1', 'Lucía', '2026-12-08T16:00:00Z')], 'falla')
    fireEvent.click(await screen.findByRole('button', { name: '1 aviso de la agenda' }))
    expect(await screen.findByRole('menuitem', { name: /Lucía Ruiz/ })).toBeTruthy()
  })

  it('sin avisos no muestra número y lo dice al abrirla', async () => {
    serve([])
    const bell = await screen.findByRole('button', { name: 'Sin avisos de la agenda' })
    expect(bell.querySelector('.campana-cuenta')).toBeNull()
    fireEvent.click(bell)
    expect(await screen.findByText('No hay reservaciones por confirmar ni cambios de pacientes.')).toBeTruthy()
  })

  it('muestra 3 avisos y «Ver más» abre una ventana con todos', async () => {
    const names = ['Lucía', 'Mario', 'Nora', 'Óscar']
    serve(names.map((n, i) => request(`r${i}`, n, `2026-12-1${i}T16:00:00Z`)))
    fireEvent.click(await screen.findByRole('button', { name: '4 avisos de la agenda' }))
    await screen.findByRole('menuitem', { name: /Lucía Ruiz/ })
    expect(screen.queryByRole('menuitem', { name: /Óscar Ruiz/ })).toBeNull()
    fireEvent.click(screen.getByRole('menuitem', { name: 'Ver más' }))
    const all = await screen.findByRole('dialog', { name: 'Avisos de la agenda' })
    for (const n of names) expect(all.textContent).toContain(`${n} Ruiz`)
    fireEvent.click(within(all).getByRole('button', { name: /Óscar Ruiz/ }))
    expect((await screen.findByRole('dialog', { name: /Óscar Ruiz/ })).textContent).toContain('Óscar Ruiz')
  })

  it('con 3 avisos no hay «Ver más»', async () => {
    serve([request('r1', 'Lucía', '2026-12-08T16:00:00Z')], [CANCELO, REPROGRAMO])
    fireEvent.click(await screen.findByRole('button', { name: '3 avisos de la agenda' }))
    await screen.findByRole('menuitem', { name: /Lucía Ruiz/ })
    expect(screen.queryByRole('menuitem', { name: 'Ver más' })).toBeNull()
  })
})
