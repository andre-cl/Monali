import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { keyring } from './crypto/keyring'

const ME = { email: 'r@ejemplo.mx', nombre: 'R', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const unlocked = (value: boolean) => vi.spyOn(keyring, 'isUnlocked').mockReturnValue(value)

/** La sesión en /api/auth/me; lo demás que pidan las pantallas, vacío (la zona en /api/org). */
const signedInAs = (rol: string) =>
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    const body = url.endsWith('/api/auth/me')
      ? { ...ME, rol }
      : url.endsWith('/api/org')
        ? { zona_horaria: 'America/Mexico_City' }
        : url.endsWith('/api/panel')
          ? { ofrecidos: [], widgets: [] }
          : url.includes('/api/pacientes/pagina?')
            ? { total: 0, pacientes: [] }
            : []
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })

const respond = (status: number, body: unknown) =>
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
  )

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('App', () => {
  it('sin sesión lleva a iniciar sesión', async () => {
    respond(403, { detail: 'Inicia sesión.', code: 'sin_sesion' })
    render(<App initialPath="/pacientes" />)
    expect(await screen.findByRole('heading', { name: 'Iniciar sesión' })).toBeTruthy()
    expect(screen.queryByRole('link', { name: /Instalación nueva/ })).toBeNull()
  })

  it.each([
    [true, '/', 'Bienvenida a Monali'],
    [false, '/bienvenida', 'Iniciar sesión'],
  ])('instalación pendiente=%s: %s lleva a «%s»', async (pendiente, path, heading) => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) =>
      String(input).endsWith('/api/setup')
        ? new Response(JSON.stringify({ pendiente }), { status: 200, headers: { 'Content-Type': 'application/json' } })
        : new Response(JSON.stringify({ detail: 'Inicia sesión.', code: 'sin_sesion' }), {
            status: 403,
            headers: { 'Content-Type': 'application/json' },
          }),
    )
    render(<App initialPath={path} />)
    expect(await screen.findByRole('heading', { name: heading })).toBeTruthy()
  })

  it('con sesión muestra el muro con las secciones de su rol y el enlace para saltar', async () => {
    unlocked(true)
    signedInAs('recepcionista')
    render(<App initialPath="/agenda" />)
    expect(await screen.findByRole('heading', { name: 'Agenda' })).toBeTruthy()
    const nav = screen.getByRole('navigation', { name: 'Navegación principal' })
    const links = nav.querySelectorAll('a')
    expect([...links].map((a) => a.textContent)).toEqual(['Inicio', 'Agenda', 'Pacientes'])
    expect(nav.querySelector('[aria-current="page"]')?.textContent).toBe('Agenda')
    expect(screen.getByRole('link', { name: 'Saltar al contenido' }).getAttribute('href')).toBe('#contenido')
    expect(document.querySelector('.pie a[href="/acerca"]')).toBeNull() // «Acerca de» vive en la configuración
    expect(document.querySelector('.muro .atribucion')).toBeNull() // sin marca propia el riel ya dice Monali
    fireEvent.click(screen.getByRole('button', { name: 'Configuración' }))
    const ajustes = await screen.findByRole('dialog', { name: 'Configuración' })
    const tabs = within(ajustes).getAllByRole('tab').map((tab) => tab.textContent)
    expect(tabs).toEqual(['Preferencias', 'Mi cuenta', 'Inicio', 'Organización', 'Acerca de'])
    expect(within(ajustes).getByRole('group', { name: 'Idioma' })).toBeTruthy()
    fireEvent.click(within(ajustes).getByRole('tab', { name: 'Acerca de' }))
    expect(await within(ajustes).findByRole('heading', { name: 'Acerca de Monali' })).toBeTruthy()
  })

  it('con marca propia muestra nombre, logo y color, y la leyenda «Basado en Monali» sigue en el pie y en Acerca de', async () => {
    unlocked(true)
    const marca = { id: 1, nombre: 'Clínica Sintética', modo: 'mono', color: '#1f5fa8', logo: true }
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      const body = url.endsWith('/api/auth/me') ? { ...ME, rol: 'recepcionista', organizacion: marca } : url.endsWith('/api/org') ? { zona_horaria: 'America/Mexico_City' } : []
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/agenda" />)
    expect(await screen.findByRole('heading', { name: 'Agenda' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Clínica Sintética' }).querySelector('img')?.getAttribute('src')).toBe('/api/org/logo')
    expect(document.documentElement.style.getPropertyValue('--marca')).toBe('#1f5fa8')
    expect(document.querySelector('.muro .atribucion')?.textContent).toBe('Basado en Monali')
    fireEvent.click(screen.getByRole('button', { name: 'Configuración' }))
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Configuración' })).getByRole('tab', { name: 'Acerca de' }))
    expect(await screen.findAllByText('Basado en Monali')).toHaveLength(2) // pie y Acerca de
    cleanup()
    expect(document.documentElement.dataset.marca).toBeUndefined() // al salir no queda la marca
  })

  it('salir pide confirmación y cancelar no cierra la sesión', async () => {
    unlocked(true)
    const fetch = signedInAs('recepcionista')
    render(<App initialPath="/agenda" />)
    expect(await screen.findByRole('heading', { name: 'Agenda' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Salir' }))
    const confirm = await screen.findByRole('dialog', { name: '¿Salir de Monali?' })
    fireEvent.click(within(confirm).getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(fetch.mock.calls.some(([url]) => String(url).endsWith('/api/auth/logout'))).toBe(false)
  })

  it('el riel se compacta a solo íconos y recuerda la preferencia en este navegador', async () => {
    unlocked(true)
    signedInAs('recepcionista')
    render(<App initialPath="/agenda" />)
    expect(await screen.findByRole('heading', { name: 'Agenda' })).toBeTruthy()
    const toggle = screen.getByRole('button', { name: 'Compactar menú' })
    expect(toggle.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-pressed')).toBe('true')
    expect(document.querySelector('.shell')?.getAttribute('data-compacto')).toBe('true')
    expect(localStorage.getItem('monali.riel')).toBe('compacto')
    // La etiqueta sigue siendo el nombre accesible del enlace.
    expect(screen.getByRole('link', { name: 'Agenda' }).getAttribute('title')).toBe('Agenda')
    fireEvent.click(toggle)
    expect(localStorage.getItem('monali.riel')).toBe('completo')
  })

  it('con la sesión viva pero las llaves cerradas pide la contraseña', async () => {
    unlocked(false)
    respond(200, { ...ME, rol: 'terapeuta' })
    render(<App initialPath="/pacientes" />)
    expect(await screen.findByRole('heading', { name: 'Expiró tu sesión' })).toBeTruthy()
    expect(screen.getByLabelText('Contraseña')).toBeTruthy()
  })

  it('una sesión sin verificar el segundo factor va al paso del código', async () => {
    unlocked(false)
    respond(200, { ...ME, rol: 'terapeuta', requiere_2fa: true, factores: [{ id: 'x', tipo: 'totpdevice', nombre: '' }] })
    render(<App initialPath="/agenda" />)
    expect(await screen.findByRole('heading', { name: 'Segundo paso' })).toBeTruthy()
  })

  it('la lista de pacientes anuncia cuántos encontró', async () => {
    unlocked(true)
    signedInAs('recepcionista')
    render(<App initialPath="/pacientes" />)
    expect(await screen.findByText('0 pacientes')).toBeTruthy()
    expect(screen.getByText('0 pacientes').getAttribute('role')).toBe('status')
  })

  it('la lista de pacientes refleja al momento un alta y un archivado', async () => {
    unlocked(true)
    // Un servidor mínimo con estado: lo que se da de alta o se archiva cambia lo que lista.
    const patients: Record<string, unknown>[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      let body: unknown = []
      if (url.endsWith('/api/auth/me')) body = { ...ME, rol: 'admin' }
      else if (url.endsWith('/api/org')) body = { zona_horaria: 'America/Mexico_City' }
      else if (url.endsWith('/api/pacientes') && method === 'POST') {
        body = { ...JSON.parse(String(init?.body)), id: 1, alta: '2026-11-18', ultima_atencion: null, archivado: null }
        patients.push(body as Record<string, unknown>)
      } else if (url.endsWith('/api/pacientes/1/archivar')) {
        patients[0].archivado = '2026-11-18'
        body = {}
      } else if (url.endsWith('/api/pacientes/1')) body = patients[0]
      else if (url.includes('/api/pacientes/pagina?')) {
        const shown = patients.filter((p) => !p.archivado)
        body = { total: shown.length, pacientes: shown }
      }
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    const toList = () => fireEvent.click(within(screen.getByRole('navigation', { name: 'Navegación principal' })).getByRole('link', { name: 'Pacientes' }))
    render(<App initialPath="/pacientes" />)
    expect(await screen.findByText('0 pacientes')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Nuevo paciente' }))
    fireEvent.change(await screen.findByLabelText('Nombres'), { target: { value: 'Mariana' } })
    fireEvent.change(screen.getByLabelText('Apellidos'), { target: { value: 'Cortés Ibarra' } })
    fireEvent.click(screen.getByRole('button', { name: 'Dar de alta' }))
    expect(await screen.findByRole('heading', { name: 'Mariana Cortés Ibarra' })).toBeTruthy()
    // Una flecha para volver; la fecha de alta va bajo el nombre, no como fila de la ficha.
    expect(screen.getByRole('link', { name: 'Volver a pacientes' })).toBeTruthy()
    expect(screen.queryByText('Alta')).toBeNull()
    toList()
    expect(await screen.findByText('1 paciente')).toBeTruthy()

    fireEvent.click(screen.getByRole('link', { name: 'Mariana Cortés Ibarra' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Archivar' }))
    // Archivar pide confirmación: el primer clic no archiva.
    expect(screen.getByText(/Archivar a este paciente/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Volver a activos' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Sí, archivar' }))
    expect(await screen.findByRole('button', { name: 'Volver a activos' })).toBeTruthy()
    toList()
    expect(await screen.findByText('0 pacientes')).toBeTruthy()
  })

  it('el auditor empieza en Inicio', async () => {
    unlocked(true)
    signedInAs('auditor')
    render(<App initialPath="/" />)
    expect(await screen.findByRole('heading', { name: 'Inicio' })).toBeTruthy()
  })

  it('un error del servidor ofrece reintentar', async () => {
    respond(500, {})
    render(<App initialPath="/" />)
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Volver a intentar' })).toBeTruthy()
  })
})
