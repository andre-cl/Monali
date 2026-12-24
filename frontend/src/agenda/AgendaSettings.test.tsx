import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { ScheduleSettings } from './AgendaSettings'
import { exceptionBody } from './dates'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const BASE = { tipo: 'bloqueo', desdeFecha: '2026-12-10', desdeHora: '10:00', hastaFecha: '2026-12-12', hastaHora: '12:00', todoElDia: false, rango: false }

describe('exceptionBody', () => {
  it('un solo día termina el mismo día aunque quede una fecha de fin vieja', () => {
    expect(exceptionBody(BASE)).toEqual({ tipo: 'bloqueo', desde: '2026-12-10T10:00', hasta: '2026-12-10T12:00' })
  })
  it('un solo día y todo el día va hasta las 00:00 del día siguiente', () => {
    expect(exceptionBody({ ...BASE, todoElDia: true })).toEqual({ tipo: 'bloqueo', desde: '2026-12-10T00:00', hasta: '2026-12-11T00:00' })
  })
  it('varios días usa la fecha de fin', () => {
    expect(exceptionBody({ ...BASE, rango: true })).toEqual({ tipo: 'bloqueo', desde: '2026-12-10T10:00', hasta: '2026-12-12T12:00' })
  })
  it('todo el día solo aplica a «no disponible»', () => {
    expect(exceptionBody({ ...BASE, tipo: 'extra', todoElDia: true }).desde).toBe('2026-12-10T10:00')
  })
})

function serve() {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    let body: unknown = {}
    if (url.endsWith('/api/auth/me')) {
      body = { email: 'x@ejemplo.mx', nombre: 'Mariana Sintética', cedula: '1234567', rol: 'terapeuta', organizacion: { id: 1, nombre: 'Consultorio', modo: 'single' }, requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: false, bloqueo_minutos: 0, factores: [] }
    } else if (url.endsWith('/api/agenda/terapeutas')) {
      body = [{ id: 7, nombre: 'Mariana Sintética' }]
    } else if (url.includes('/api/agenda/disponibilidad/')) {
      body = { reglas: [], excepciones: [], descanso: 10, festivos: false }
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ScheduleSettings />
    </QueryClientProvider>,
  )
}

describe('Excepciones del horario', () => {
  it('el formulario está plegado tras «Agregar excepción» y elige un día o varios', async () => {
    serve()
    const open = await screen.findByRole('button', { name: 'Agregar excepción' })
    expect(screen.queryByText('Fecha de inicio')).toBeNull()

    fireEvent.click(open)
    expect((screen.getByRole('radio', { name: 'Un solo día' }) as HTMLInputElement).checked).toBe(true)
    expect(screen.getByText('Fecha', { selector: '.fecha-etiqueta' })).toBeTruthy()
    expect(screen.queryByText('Fecha de fin')).toBeNull()

    fireEvent.click(screen.getByRole('radio', { name: 'Varios días' }))
    expect(screen.getByText('Fecha de inicio')).toBeTruthy()
    expect(screen.getByText('Fecha de fin')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByText('Fecha de inicio')).toBeNull()
    expect(screen.getByRole('button', { name: 'Agregar excepción' })).toBeTruthy()
  })
})
