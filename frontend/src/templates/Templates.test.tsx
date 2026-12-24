import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const LISTA = [
  { id: 1, clave: 'soap', nombre: 'SOAP', incluida: true, version: 1, predeterminada: true },
  { id: 7, clave: 'mia', nombre: 'Mía', incluida: false, version: 3, predeterminada: false },
]
const YAML = 'clave: otra\nnombre: Otra\n'

/** Sirve la lista; `importar` es el estado con que responde el POST. Devuelve los cuerpos que recibió. */
const serve = (importar = 200) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const enviados: unknown[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    let status = 200
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.includes('/api/plantillas/1?')) body = { id: 1, clave: 'soap', fuente: YAML }
    else if (url.includes('/api/plantillas?') && init?.method === 'POST') {
      enviados.push(JSON.parse(String(init.body)))
      status = importar
      body = status === 200 ? { id: 9, clave: 'otra', definicion: { nombre: 'Otra' } } : { detail: "Ya hay una plantilla con la clave 'otra'." }
    } else if (url.includes('/api/plantillas?')) body = LISTA
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/agenda?ajustes=plantillas" />)
  return enviados
}

const importar = async () => {
  await screen.findByRole('button', { name: 'Importar' })
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  fireEvent.change(input, { target: { files: [new File([YAML], 'otra.yaml')] } })
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Lista de plantillas', () => {
  it('el nombre no es liga; Editar abre la propia y copia la incluida', async () => {
    serve()
    const soap = await screen.findByRole('row', { name: /SOAP/ })
    expect(within(soap).queryByRole('link', { name: 'SOAP' })).toBeNull()
    expect(within(soap).getByRole('link', { name: /Editar/ }).getAttribute('href')).toBe('/plantillas/nueva?desde=1')
    const mia = screen.getByRole('row', { name: /Mía/ })
    expect(within(mia).getByRole('link', { name: /Editar/ }).getAttribute('href')).toBe('/plantillas/7')
    expect(screen.queryByRole('columnheader', { name: 'Origen' })).toBeNull()
  })

  it('Compartir descarga el YAML y lo avisa', async () => {
    serve()
    const crear = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:x')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const soap = await screen.findByRole('row', { name: /SOAP/ })
    fireEvent.click(within(soap).getByRole('button', { name: /Compartir/ }))
    expect(await screen.findByText('Se descargó soap.yaml')).toBeTruthy()
    expect(click).toHaveBeenCalled()
    expect(await (crear.mock.calls[0][0] as Blob).text()).toBe(YAML)
  })

  it('Importar manda el archivo y avisa', async () => {
    const enviados = serve()
    await importar()
    expect(await screen.findByText('Se importó Otra')).toBeTruthy()
    expect(enviados).toEqual([{ fuente: YAML }])
  })

  it('Importar una clave repetida avisa el error', async () => {
    serve(409)
    await importar()
    await waitFor(() => expect(screen.getByText("Ya hay una plantilla con la clave 'otra'.")).toBeTruthy())
  })
})
