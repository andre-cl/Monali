import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'a@ejemplo.mx', nombre: 'Dra. Ruiz', rol: 'terapeuta', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const DETALLE = { uid: 'abc', responsable: 1, pacientes: [], version_llave: 1, rotacion_pendiente: false, creado: '2026-11-20T10:00:00Z', acceso: null, llaves: [], secciones: {}, adjuntos: [] }

type Estado = { disponible: boolean; modo?: string; directo?: { base_url: string; modelo: string } | null }
const REGLAS = { patrones: { CURP: '[A-Z]{4}\\d{6}[HM][A-Z]{5}[A-Z0-9]\\d' }, nombres: ['Ana Prueba'], instrucciones: { pregunta: 'Responde solo con el expediente.' } }

/** Expediente con la IA disponible o no; devuelve las llamadas POST a /api/ia y al proveedor. */
const serve = (disponible: boolean, estado: Partial<Estado> = {}) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const calls: [string, unknown][] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.includes('/api/auth/csrf')) body = {}
    else if (url.endsWith('/api/expedientes/abc')) body = DETALLE
    else if (url.endsWith('/api/ia/estado')) body = { disponible, modo: 'standard', directo: null, ...estado }
    else if (url.endsWith('/reglas')) body = REGLAS
    else if (url.startsWith('http://localhost:11434/')) {
      calls.push([url, JSON.parse(String(init?.body))])
      body = { choices: [{ message: { content: 'Duerme mejor, [PERSONA_1].' } }] }
    } else if (url.endsWith('/uso')) {
      calls.push([url, JSON.parse(String(init?.body))])
      return new Response(null, { status: 204 })
    } else if (url.includes('/api/ia/')) {
      calls.push([url, JSON.parse(String(init?.body))])
      body = url.endsWith('/desidentificar')
        ? { texto: '¿Cómo duerme [PERSONA_1]?', mapa: { '[PERSONA_1]': 'Ana' } }
        : { respuesta: 'Duerme mejor, [PERSONA_1].' }
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/expedientes/abc" />)
  return calls
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('IA en el expediente (13c)', () => {
  it('sin IA disponible no hay pestaña', async () => {
    serve(false)
    await screen.findByRole('tab', { name: 'Notas' })
    expect(screen.queryByRole('tab', { name: 'IA' })).toBeNull()
  })

  it('muestra la vista previa y solo envía al confirmar; la respuesta vuelve con nombres y aviso', async () => {
    const calls = serve(true)
    fireEvent.click(await screen.findByRole('tab', { name: 'IA' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Pregunta' }), { target: { value: '¿Cómo duerme Ana?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Preguntar' }))
    expect(await screen.findByText('¿Cómo duerme [PERSONA_1]?')).toBeTruthy()
    expect(calls.map(([u]) => u)).toEqual(['/api/ia/expedientes/abc/desidentificar'])
    const [, deid] = calls[0] as [string, { texto: string; nombres: string[] }]
    expect(deid.texto.startsWith('¿Cómo duerme Ana?')).toBe(true)
    expect(deid.nombres).toContain('Dra. Ruiz')

    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }))
    expect(await screen.findByText('Duerme mejor, Ana.')).toBeTruthy()
    expect(screen.getByText('Generado por IA, verifica.')).toBeTruthy()
    expect(calls[1]).toEqual(['/api/ia/expedientes/abc/consultar', { funcion: 'pregunta', texto: '¿Cómo duerme [PERSONA_1]?' }])
  })

  it('cancelar la vista previa no envía nada', async () => {
    const calls = serve(true)
    fireEvent.click(await screen.findByRole('tab', { name: 'IA' }))
    fireEvent.click(screen.getByRole('button', { name: 'Resumen breve' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Enviar' })).toBeNull())
    expect(calls.map(([u]) => u)).toEqual(['/api/ia/expedientes/abc/desidentificar'])
  })
})

describe('IA en el expediente en E2E (13d)', () => {
  const preguntar = async () => {
    fireEvent.click(await screen.findByRole('tab', { name: 'IA' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Pregunta' }), { target: { value: '¿Cómo duerme Ana Prueba?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Preguntar' }))
    expect(await screen.findByText(/¿Cómo duerme \[PERSONA_1\]\?/)).toBeTruthy()
  }

  it('enmascara en el navegador y llama directo al proveedor solo al confirmar', async () => {
    const calls = serve(true, { modo: 'e2e', directo: { base_url: 'http://localhost:11434/v1', modelo: 'llama3.1' } })
    await preguntar()
    expect(calls).toEqual([]) // nada salió: ni a /desidentificar ni al proveedor
    expect(screen.getByText(/sin detector de nombres/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }))
    expect(await screen.findByText('Duerme mejor, Ana Prueba.')).toBeTruthy()
    expect(calls.map(([u]) => u)).toEqual(['/api/ia/expedientes/abc/uso', 'http://localhost:11434/v1/chat/completions'])
    const [, chat] = calls[1] as [string, { model: string; messages: { role: string; content: string }[] }]
    expect(chat.model).toBe('llama3.1')
    expect(chat.messages[0]).toEqual({ role: 'system', content: 'Responde solo con el expediente.' })
    expect(chat.messages[1].content.startsWith('<expediente>\n¿Cómo duerme [PERSONA_1]?')).toBe(true)
    expect(JSON.stringify(calls)).not.toContain('Ana Prueba')
  })

  it('sin ruta directa pide aceptar la advertencia antes de pasar por el servidor', async () => {
    const calls = serve(true, { modo: 'e2e', directo: null })
    await preguntar()
    const enviar = screen.getByRole('button', { name: 'Enviar' })
    expect(enviar.hasAttribute('disabled') || enviar.getAttribute('data-disabled') !== null).toBe(true)
    fireEvent.click(screen.getByRole('checkbox', { name: /pasará por el servidor/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }))
    expect(await screen.findByText('Duerme mejor, Ana Prueba.')).toBeTruthy()
    expect(calls.map(([u]) => u)).toEqual(['/api/ia/expedientes/abc/consultar'])
    expect(calls[0][1]).toMatchObject({ funcion: 'pregunta', advertencia_aceptada: true })
    expect(JSON.stringify(calls)).not.toContain('Ana Prueba')
  })
})
