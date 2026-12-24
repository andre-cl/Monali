import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'
import type { ChannelInfo } from './Channels'

const ME = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const CANALES: ChannelInfo[] = [
  { canal: 'telegram', activo: true, campos: [{ nombre: 'token', secreto: true }], valores: {}, guardados: ['token'] },
  { canal: 'wame', activo: true, campos: [], valores: {}, guardados: [] },
  { canal: 'email', activo: false, campos: [{ nombre: 'host', secreto: false }], valores: {}, guardados: [] },
]

const ENTREGAS = [
  { evento: 'aprobada', estado: 'enviado', canal: 'email', error: '', creado: '2026-11-20T10:00:00Z', enviado: '2026-11-20T10:00:05Z' },
  { evento: 'tarea_asignada', estado: 'sin_canal', canal: '', error: '', creado: '2026-11-20T11:00:00Z', enviado: null },
]

const MENSAJES = [
  { evento: 'aprobada', asunto: '', cuerpo: '', asunto_defecto: 'Tu cita está confirmada', cuerpo_defecto: 'Hola. X confirmó tu cita.' },
  { evento: 'cancelada', asunto: 'Cancelada', cuerpo: 'Hola {paciente}', asunto_defecto: 'Tu cita fue cancelada', cuerpo_defecto: 'Hola. X canceló tu cita.' },
]

/** Admin en Canales de aviso; devuelve las llamadas que cambian algo. */
const serve = (fail?: string) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const calls: [string, string, unknown][] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    let status = 200
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.includes('/api/auth/csrf')) body = {}
    else if (url.endsWith('/api/avisos/entregas')) body = ENTREGAS
    else if (url.endsWith('/api/avisos/mensajes')) body = MENSAJES
    else if (url.includes('/api/avisos')) {
      if (init?.method && init.method !== 'GET') {
        calls.push([init.method, url, init.body ? JSON.parse(String(init.body)) : null])
        if (fail) [status, body] = [422, { detail: fail, code: 'canal' }]
        else body = url.endsWith('/wame/prueba') ? { link: '/link-de-whatsapp-del-servidor' } : url.endsWith('/telegram/prueba') ? { link: '', bot: 'consultorio_bot' } : url.includes('/mensajes/') ? MENSAJES[1] : CANALES[0]
      } else body = CANALES
    }
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/agenda?ajustes=avisos" />)
  return calls
}

/** El panel de la pestaña de aviso elegida (Ajustes tiene sus propias pestañas por fuera). */
const panel = () => {
  const tab = within(screen.getByRole('tablist', { name: 'Canales de aviso' })).getByRole('tab', { selected: true })
  return within(document.getElementById(tab.getAttribute('aria-controls') ?? '') as HTMLElement)
}

/** Pulsa la pestaña del canal y devuelve su panel. */
const card = async (name: string) => {
  fireEvent.click(await screen.findByRole('tab', { name }))
  return panel()
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Canales de aviso', () => {
  it('cada canal va en su pestaña y solo se ve la elegida', async () => {
    serve()
    const tabs = await screen.findAllByRole('tab', { name: /Telegram|wa.me|Correo|Mensajes|Registro de avisos/ })
    expect(tabs.map((t) => t.textContent)).toEqual(['Telegram', 'wa.me', 'Correo', 'Mensajes', 'Registro de avisos'])
    expect(panel().getByLabelText(/Token/)).toBeTruthy()
    expect(screen.queryByLabelText('Teléfono')).toBeNull()
    fireEvent.click(tabs[1])
    expect(panel().getByLabelText('Teléfono')).toBeTruthy()
    expect(screen.queryByLabelText(/Token/)).toBeNull()
  })

  it('no muestra el secreto guardado y no lo reenvía si queda vacío', async () => {
    const calls = serve()
    const telegram = await card('Telegram')
    expect((telegram.getByLabelText(/Token/) as HTMLInputElement).value).toBe('')
    expect(telegram.getByText(/Ya hay uno guardado/)).toBeTruthy()
    fireEvent.click(telegram.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(calls).toEqual([['PUT', '/api/avisos/telegram', { activo: true, valores: {} }]]))
    expect(await screen.findByText('Guardado.')).toBeTruthy()
  })

  it('la prueba de wa.me da el link para abrir WhatsApp', async () => {
    const calls = serve()
    const wame = await card('wa.me')
    fireEvent.change(wame.getByLabelText('Teléfono'), { target: { value: '5512345678' } })
    fireEvent.click(wame.getByRole('button', { name: 'Enviar prueba' }))
    const link = await wame.findByRole('link', { name: 'Abrir en WhatsApp' })
    expect(link.getAttribute('href')).toBe('/link-de-whatsapp-del-servidor')
    expect(calls).toEqual([['POST', '/api/avisos/wame/prueba', { destino: '5512345678' }]])
  })

  it('los campos de un canal apagado aparecen al marcar Activo', async () => {
    const calls = serve()
    const email = await card('Correo')
    expect(email.queryByLabelText('Servidor')).toBeNull()
    fireEvent.click(email.getByRole('checkbox', { name: 'Activo' }))
    fireEvent.change(email.getByLabelText('Servidor'), { target: { value: 'smtp.ejemplo.mx' } })
    fireEvent.click(email.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(calls).toEqual([['PUT', '/api/avisos/email', { activo: true, valores: { host: 'smtp.ejemplo.mx' } }]]))
  })

  it('muestra el error del servicio', async () => {
    serve('El servicio respondió con un error (401): Unauthorized')
    const telegram = await card('Telegram')
    fireEvent.click(telegram.getByRole('button', { name: 'Enviar prueba' }))
    expect(await screen.findByText(/Unauthorized/)).toBeTruthy()
  })

  it('el registro muestra cada aviso con su estado', async () => {
    serve()
    const registro = await card('Registro de avisos')
    expect(await registro.findByText('Cita confirmada')).toBeTruthy()
    expect(registro.getByText('Enviado')).toBeTruthy()
    expect(registro.getByText('Sin canal activo')).toBeTruthy()
  })

  it('los mensajes muestran el texto por defecto y guardan el propio', async () => {
    const calls = serve()
    const mensajes = await card('Mensajes')
    const cuerpo = (await mensajes.findByLabelText('Mensaje')) as HTMLTextAreaElement
    expect(cuerpo.value).toBe('')
    expect(cuerpo.placeholder).toBe('Hola. X confirmó tu cita.')
    expect(mensajes.getByText(/\{paciente\}/)).toBeTruthy()
    fireEvent.change(cuerpo, { target: { value: 'Hola {paciente}, tu cita es el {fecha}' } })
    fireEvent.click(mensajes.getByRole('button', { name: 'Guardar' }))
    await waitFor(() =>
      expect(calls).toEqual([['PUT', '/api/avisos/mensajes/aprobada', { asunto: '', cuerpo: 'Hola {paciente}, tu cita es el {fecha}' }]]),
    )
    expect(await screen.findByText('Guardado.')).toBeTruthy()
  })

  it('restaurar vuelve al texto por defecto', async () => {
    const calls = serve()
    const mensajes = await card('Mensajes')
    fireEvent.click(await mensajes.findByRole('button', { name: /Cita confirmada/ }))
    fireEvent.click(await screen.findByRole('option', { name: 'Cita cancelada' }))
    expect(((await mensajes.findByLabelText('Mensaje')) as HTMLTextAreaElement).value).toBe('Hola {paciente}')
    fireEvent.click(mensajes.getByRole('button', { name: 'Restaurar el de por defecto' }))
    await waitFor(() => expect(calls).toEqual([['PUT', '/api/avisos/mensajes/cancelada', { asunto: '', cuerpo: '' }]]))
  })

  it('muestra el error de una variable que no existe', async () => {
    serve('Estas variables no existen: {apellidos}.')
    const mensajes = await card('Mensajes')
    fireEvent.change(await mensajes.findByLabelText('Mensaje'), { target: { value: 'Hola {apellidos}' } })
    fireEvent.click(mensajes.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText(/\{apellidos\}/)).toBeTruthy()
  })
})
