import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const CAMPOS = ['nombres', 'apellidos', 'fecha_nacimiento', 'telefono', 'pais.curp']

/** Sirve la vista previa con `errores`; devuelve los cuerpos que recibió el endpoint del CSV. */
const serve = (errores: { fila: number; mensaje: string }[]) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const cuerpos: Record<string, unknown>[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.endsWith('/api/importaciones/pacientes-csv')) {
      const pedido = JSON.parse(String(init?.body)) as Record<string, unknown>
      cuerpos.push(pedido)
      body = pedido.confirmar
        ? { creados: 1, omitidos: 1 }
        : {
            columnas: ['Nombre', 'Apellido', 'Notas'],
            campos: CAMPOS,
            mapeo: (pedido.mapeo as Record<string, string>) ?? { Nombre: 'nombres', Apellido: 'apellidos' },
            filas: [{ nombres: 'Lupe', apellidos: 'Soto' }],
            errores,
            duplicados: [3],
            total: 2,
          }
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/agenda?ajustes=importar" />)
  return cuerpos
}

const subirCsv = async () => {
  const input = await screen.findByLabelText('Archivo CSV')
  const archivo = new File(['Nombre,Apellido,Notas\nLupe,Soto,x\n'], 'pacientes.csv', { type: 'text/csv' })
  fireEvent.change(input, { target: { files: [archivo] } })
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Importar pacientes desde CSV', () => {
  it('muestra el mapeo, deja cambiarlo e importa', async () => {
    const cuerpos = serve([])
    await subirCsv()
    const notas = await screen.findByRole('combobox', { name: 'Notas' })
    expect((screen.getByRole('combobox', { name: 'Nombre' }) as HTMLSelectElement).value).toBe('nombres')
    expect(screen.getByText('Lupe')).toBeTruthy()
    expect(screen.getByText(/1 ya existe/)).toBeTruthy()
    fireEvent.change(notas, { target: { value: 'telefono' } })
    await waitFor(() => expect(cuerpos.at(-1)?.mapeo).toEqual({ Nombre: 'nombres', Apellido: 'apellidos', Notas: 'telefono' }))
    fireEvent.click(screen.getByRole('button', { name: 'Importar pacientes' }))
    expect(await screen.findByText(/Se crearon 1 pacientes/)).toBeTruthy()
    expect(cuerpos.at(-1)).toMatchObject({ confirmar: true, texto: 'Nombre,Apellido,Notas\nLupe,Soto,x\n' })
  })

  it('con errores lista las filas y no deja importar', async () => {
    serve([{ fila: 2, mensaje: 'El correo no es válido.' }])
    await subirCsv()
    const errores = await screen.findByRole('list', { name: 'Filas con error' })
    expect(within(errores).getByText(/Fila 2: El correo no es válido/)).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Importar pacientes' }) as HTMLButtonElement).disabled).toBe(true)
  })
})
