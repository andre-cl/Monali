import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'x@ejemplo.mx', nombre: 'Mariana Sintética', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: false, organizacion: null, bloqueo_minutos: 0, factores: [] }
const RESUMEN = {
  moneda: 'MXN',
  ingresos: { cobrados: '12000.00', pendientes: '800.00' },
  gastos: '8000.00',
  utilidad: '4000.00',
  citas: { por_estado: { completada: 10 }, tasa_no_asistio: 0.1 },
  pacientes: { nuevos: 2, activos: 7, inactivos: 5 },
  ocupacion: [],
}
const n = (id: string) => ({ id, w: 3, h: 2 })

/** Admin; el servidor ofrece `ofrecidos` (en desorden) y su Inicio guardado no tiene nada. */
function serve(ofrecidos: { id: string; w: number; h: number }[]) {
  const urls: string[] = []
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    urls.push(url)
    let out: unknown = []
    if (url.endsWith('/api/auth/me')) out = ME
    else if (url.endsWith('/api/org')) out = { zona_horaria: 'America/Mexico_City' }
    else if (url.endsWith('/api/panel')) out = { ofrecidos, widgets: [] }
    else if (url.includes('/api/finanzas/resumen')) out = RESUMEN
    else if (url.includes('/api/finanzas/gastos')) out = { moneda: 'MXN', gastos: [] }
    return new Response(JSON.stringify(out), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/estadisticas" />)
  return urls
}

const celdas = () => [...document.querySelectorAll('li.inicio-celda')]

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Estadísticas', () => {
  it('pestañas por categoría, con solo lo ofrecido, sin editor, y los gastos en Finanzas', async () => {
    serve([n('cobrado'), n('citas_hoy'), n('pacientes_activos'), n('pacientes_total')])
    expect(await screen.findByRole('heading', { level: 1, name: 'Estadísticas' })).toBeTruthy()
    // Sin widgets ofrecidos no hay pestaña; Finanzas siempre (lleva la tabla de gastos).
    expect((await screen.findAllByRole('tab')).map((x) => x.textContent)).toEqual(['Pacientes', 'Finanzas'])
    expect(screen.getByRole('tab', { name: 'Pacientes' }).getAttribute('aria-selected')).toBe('true')
    // El orden es el de la página, no el del servidor; Mi día (citas_hoy) no es estadística.
    await waitFor(() => expect(celdas().map((c) => c.querySelector('h2')?.textContent)).toEqual(['Pacientes atendidos', 'Pacientes activos']))
    // Sin huecos: el segundo va justo después del primero.
    expect((celdas()[1] as HTMLElement).style.getPropertyValue('--x')).toBe('4')
    expect(screen.queryByRole('link', { name: 'Editar inicio' })).toBeNull()
    fireEvent.click(screen.getByRole('tab', { name: 'Finanzas' }))
    await waitFor(() => expect(celdas().map((c) => c.querySelector('h2')?.textContent)).toEqual(['Cobrado']))
    expect(await screen.findByRole('heading', { name: 'Gastos del periodo' })).toBeTruthy()
  })

  it('Diagnósticos ocupa las 8 filas visibles, no la mitad', async () => {
    serve([{ id: 'diagnosticos_frecuentes', w: 12, h: 4 }])
    fireEvent.click(await screen.findByRole('tab', { name: 'Diagnósticos' }))
    await waitFor(() => expect((celdas()[0] as HTMLElement).style.getPropertyValue('--h')).toBe('8'))
  })

  it('pacientes atendidos = activos + inactivos', async () => {
    serve([n('pacientes_total')])
    await waitFor(() => expect(celdas()[0]?.querySelector('.widget-valor')?.textContent).toBe('12'))
  })

  it('por omisión, del 1º al último día del mes en curso; solo Desde y Hasta, y un rango libre compara con los mismos días antes', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-18T12:00:00'))
    const urls = serve([n('cobrado')])
    const resumen = () => urls.filter((u) => u.includes('/api/finanzas/resumen'))
    await waitFor(() => expect(resumen()).toContain('/api/finanzas/resumen?desde=2026-12-01&hasta=2027-01-01'))
    expect(resumen()).toContain('/api/finanzas/resumen?desde=2026-11-01&hasta=2026-12-01')
    expect(screen.getByRole('group', { name: 'Desde' }).textContent).toContain('01/12/2026')
    expect(screen.getByRole('group', { name: 'Hasta' }).textContent).toContain('31/12/2026')

    // Sin el atajo ‹ mes ›: el rango solo se cambia con Desde y Hasta.
    expect(screen.queryByRole('button', { name: 'Mes anterior' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Mes siguiente' })).toBeNull()

    // Noviembre completo: Desde 01/12 → 01/11; Hasta 31/12 → 30/12 → 30/11 (noviembre no tiene 31).
    const segmento = (campo: string, i: number) => within(screen.getByRole('group', { name: campo })).getAllByRole('spinbutton')[i]
    for (const [campo, i] of [['Desde', 1], ['Hasta', 0], ['Hasta', 1]] as const) {
      segmento(campo, i).focus()
      fireEvent.keyDown(segmento(campo, i), { key: 'ArrowDown' })
    }
    await waitFor(() => expect(resumen()).toContain('/api/finanzas/resumen?desde=2026-11-01&hasta=2026-12-01'))
    await waitFor(() => expect(screen.getByRole('group', { name: 'Hasta' }).textContent).toContain('30/11/2026'))

    // 1–29 nov no es un mes completo: compara con los 29 días justo antes.
    const dia = (campo: string) => segmento(campo, 0)
    dia('Hasta').focus()
    fireEvent.keyDown(dia('Hasta'), { key: 'ArrowDown' })
    await waitFor(() => expect(resumen()).toContain('/api/finanzas/resumen?desde=2026-11-01&hasta=2026-11-30'))
    expect(resumen()).toContain('/api/finanzas/resumen?desde=2026-10-03&hasta=2026-11-01')

    // Desde después de Hasta: error y no se pide nada nuevo.
    const antes = resumen().length
    const mes = within(screen.getByRole('group', { name: 'Desde' })).getAllByRole('spinbutton')[1]
    mes.focus()
    fireEvent.keyDown(mes, { key: 'ArrowUp' }) // 01/12/2026, después del 29 nov
    expect(await screen.findByText('«Hasta» debe ser igual o posterior a «Desde».')).toBeTruthy()
    expect(resumen()).toHaveLength(antes)
    vi.useRealTimers()
  })
})
