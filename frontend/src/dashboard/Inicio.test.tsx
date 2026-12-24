import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'
import type { Caja } from './acomodo'
import { rango } from './panel'

const ME = { email: 'x@ejemplo.mx', nombre: 'Mariana Sintética', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: false, organizacion: null, bloqueo_minutos: 0, factores: [] }
const RESUMEN = {
  moneda: 'MXN',
  ingresos: { cobrados: '12000.00', pendientes: '800.00' },
  gastos: '8000.00',
  utilidad: '4000.00',
  citas: { por_estado: { completada: 10 }, tasa_no_asistio: 0.1 },
  pacientes: { nuevos: 2, activos: 7, inactivos: 1 },
  ocupacion: [],
}
const caja = (id: string, x: number, y: number, w = 3, h = 2): Caja => ({ id, x, y, w, h })

/** Admin con `widgets` puestos; devuelve las escrituras a /api/panel. */
function serve(widgets: Caja[], path: string) {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const puts: unknown[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    let out: unknown = []
    if (url.endsWith('/api/auth/me')) out = ME
    else if (url.endsWith('/api/org')) out = { zona_horaria: 'America/Mexico_City' }
    else if (url.endsWith('/api/panel')) {
      const body = init?.body ? JSON.parse(String(init.body)) : null
      if (method === 'PUT') puts.push(body)
      out = { ofrecidos: [{ id: 'cobrado', w: 3, h: 2 }, { id: 'gastos', w: 3, h: 2 }, { id: 'pacientes_activos', w: 3, h: 2 }], widgets: method === 'PUT' ? body.widgets : widgets }
    } else if (url.includes('/api/finanzas/resumen')) out = RESUMEN
    return new Response(JSON.stringify(out), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath={path} />)
  return puts
}

const celdas = () => [...document.querySelectorAll('li.inicio-celda')]

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Inicio', () => {
  it('dibuja cada subpanel en su caja, en orden de lectura, y omite lo que no conoce', async () => {
    serve([caja('gastos', 3, 0), caja('inventado', 6, 0), caja('cobrado', 0, 0)], '/')
    expect(await screen.findByRole('heading', { name: 'Inicio' })).toBeTruthy()
    await waitFor(() => expect(celdas()).toHaveLength(2))
    expect(celdas().map((c) => c.querySelector('h2')?.textContent)).toEqual(['Cobrado', 'Gastos'])
    expect((celdas()[1] as HTMLElement).style.getPropertyValue('--x')).toBe('4')
    // Ya no hay un mes para todo: cada widget lleva el suyo.
    expect(screen.queryByRole('button', { name: 'Mes anterior' })).toBeNull()
  })

  it('el menú ⋮ de un widget cambia su periodo y lo guarda', async () => {
    const puts = serve([caja('cobrado', 0, 0)], '/')
    fireEvent.click(await screen.findByRole('button', { name: 'Opciones de Cobrado' }))
    fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Semana pasada' }))
    const nueva = { ...caja('cobrado', 0, 0), periodo: 'semana' as const, atras: 1 }
    await waitFor(() => expect(puts).toEqual([{ widgets: [nueva] }]))
    const { desde, hasta } = rango(nueva)
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([u]) => String(u).includes(`resumen?desde=${desde}&hasta=${hasta}`))).toBe(true))
  })

  it('el ⋮ de «Para la siguiente sesión» elige de qué cita sale y lo guarda', async () => {
    const puts = serve([caja('siguiente_sesion', 0, 0, 4, 4)], '/')
    fireEvent.click(await screen.findByRole('button', { name: 'Opciones de Para la siguiente sesión' }))
    expect(screen.getByRole('menuitemradio', { name: 'La próxima de hoy' }).getAttribute('aria-checked')).toBe('true')
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'La próxima, aunque sea otro día' }))
    await waitFor(() => expect(puts).toEqual([{ widgets: [{ ...caja('siguiente_sesion', 0, 0, 4, 4), alcance: 'proxima' }] }]))
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([u]) => String(u).includes('/api/mi-dia/siguiente?alcance=proxima'))).toBe(true))
  })

  it('una cifra no desplaza ni es parada de tabulación; una gráfica sí', async () => {
    serve([caja('cobrado', 0, 0), caja('ocupacion', 3, 0, 6, 4)], '/')
    await waitFor(() => expect(celdas()).toHaveLength(2))
    const [cifra, grafica] = celdas().map((c) => c.querySelector('section.widget')!)
    expect(cifra.classList.contains('widget-cifra')).toBe(true)
    expect(cifra.hasAttribute('tabindex')).toBe(false)
    expect(grafica.classList.contains('widget-cifra')).toBe(false)
    expect(grafica.getAttribute('tabindex')).toBe('0')
    // La comparación puede cortarse con «…»: el texto completo queda en title.
    await waitFor(() => {
      const comparacion = celdas()[0].querySelector<HTMLElement>('.widget-comparacion')
      expect(comparacion?.title).toMatch(/^Igual|frente|Sin/)
      expect(comparacion?.title).toBe(comparacion?.textContent)
    })
  })

  it('los bloques que no filtran no llevan menú', async () => {
    serve([caja('citas_hoy', 0, 0, 8, 4)], '/')
    await waitFor(() => expect(celdas()).toHaveLength(1))
    expect(screen.queryByRole('button', { name: /^Opciones de/ })).toBeNull()
  })

  it('vacío, ofrece editarlo', async () => {
    serve([], '/')
    expect(await screen.findByRole('link', { name: 'Editar inicio' })).toBeTruthy()
  })
})

describe('Editar inicio', () => {
  const pieza = (nombre: string) => screen.getByRole('listitem', { name: new RegExp(`^${nombre}:`) })

  it('con el teclado mueve, deshace, rehace y guarda la caja nueva', async () => {
    const puts = serve([caja('cobrado', 0, 0)], '/inicio/editar')
    await screen.findByRole('heading', { name: 'Editar inicio' })
    fireEvent.keyDown(pieza('Cobrado'), { key: 'ArrowRight' })
    expect(pieza('Cobrado').getAttribute('aria-label')).toContain('columna 2, fila 1')
    fireEvent.keyDown(pieza('Cobrado'), { key: 'ArrowDown', shiftKey: true })
    expect(pieza('Cobrado').getAttribute('aria-label')).toContain('3 de ancho por 3 de alto')
    fireEvent.click(screen.getByRole('button', { name: 'Deshacer' }))
    expect(pieza('Cobrado').getAttribute('aria-label')).toContain('3 de ancho por 2 de alto')
    fireEvent.click(screen.getByRole('button', { name: 'Deshacer' }))
    expect(pieza('Cobrado').getAttribute('aria-label')).toContain('columna 1')
    fireEvent.click(screen.getByRole('button', { name: 'Rehacer' }))
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(puts).toEqual([{ widgets: [caja('cobrado', 1, 0)] }]))
    expect(await screen.findByRole('heading', { name: 'Inicio' })).toBeTruthy()
  })

  it('no deja encimar: avisa y la caja se queda donde estaba', async () => {
    serve([caja('cobrado', 0, 0), caja('gastos', 3, 0)], '/inicio/editar')
    await screen.findByRole('heading', { name: 'Editar inicio' })
    fireEvent.keyDown(pieza('Cobrado'), { key: 'ArrowRight' })
    expect(screen.getByText('Cobrado no cabe ahí.')).toBeTruthy()
    expect(pieza('Cobrado').getAttribute('aria-label')).toContain('columna 1')
    expect((screen.getByRole('button', { name: 'Deshacer' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('el menú agrega lo que falta en el primer hueco; Supr quita', async () => {
    const puts = serve([caja('cobrado', 0, 0)], '/inicio/editar')
    const menu = await screen.findByRole('complementary', { name: 'Subpaneles' })
    expect(within(menu).queryByRole('button', { name: 'Cobrado' })).toBeNull()
    fireEvent.click(within(menu).getByRole('button', { name: 'Gastos' }))
    expect(pieza('Gastos').getAttribute('aria-label')).toContain('columna 4, fila 1')
    fireEvent.keyDown(pieza('Cobrado'), { key: 'Delete' })
    expect(screen.queryByRole('listitem', { name: /^Cobrado:/ })).toBeNull()
    expect(within(menu).getByRole('button', { name: 'Cobrado' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(puts).toEqual([{ widgets: [caja('gastos', 3, 0)] }]))
  })

  it('con la pantalla llena, el menú avisa que no hay lugar y no agrega', async () => {
    // Doce filas ocupadas de orilla a orilla: Inicio no pasa de una pantalla.
    serve([caja('cobrado', 0, 0, 12, 12)], '/inicio/editar')
    const menu = await screen.findByRole('complementary', { name: 'Subpaneles' })
    fireEvent.click(within(menu).getByRole('button', { name: 'Gastos' }))
    expect(screen.getByText('Gastos ya no cabe en la pantalla: haz lugar primero.')).toBeTruthy()
    expect(screen.queryByRole('listitem', { name: /^Gastos:/ })).toBeNull()
    expect(document.querySelectorAll('.inicio-hueco')).toHaveLength(12 * 12)
  })

  it('el periodo también se elige al editar y se guarda con lo demás', async () => {
    const puts = serve([caja('cobrado', 0, 0)], '/inicio/editar')
    fireEvent.click(await screen.findByRole('button', { name: 'Opciones de Cobrado' }))
    fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Mes pasado' }))
    expect(puts).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(puts).toEqual([{ widgets: [{ ...caja('cobrado', 0, 0), periodo: 'mes', atras: 1 }] }]))
  })

  it('salir con cambios sin guardar pregunta antes', async () => {
    serve([caja('cobrado', 0, 0)], '/inicio/editar')
    await screen.findByRole('heading', { name: 'Editar inicio' })
    fireEvent.keyDown(pieza('Cobrado'), { key: 'ArrowRight' })
    fireEvent.click(screen.getByRole('link', { name: 'Salir' }))
    expect(await screen.findByRole('heading', { name: '¿Salir sin guardar?' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Salir sin guardar' }))
    expect(await screen.findByRole('heading', { name: 'Inicio' })).toBeTruthy()
  })
})
