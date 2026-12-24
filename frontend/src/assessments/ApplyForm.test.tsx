import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { ApplyForm } from './ApplyForm'
import type { AssessmentDefinition } from './score'

const opciones = [0, 1, 2, 3].map((valor) => ({ valor, etiqueta: `Opción ${valor}` }))
const DEF: AssessmentDefinition = {
  clave: 'sintetica',
  nombre: 'Prueba sintética',
  opciones,
  reactivos: [
    { id: 'a', texto: 'Primero' },
    { id: 'b', texto: 'Segundo' },
    { id: 'c', texto: 'Comentario', tipo: 'texto' },
  ],
}

describe('ApplyForm', () => {
  afterEach(cleanup)

  it('dice cuántos reactivos calificables van contestados (los de texto son opcionales y no cuentan)', () => {
    render(<ApplyForm definition={DEF} onSubmit={vi.fn()} />)
    expect(screen.getByText('0 de 2 contestados')).toBeTruthy()
    fireEvent.click(screen.getAllByRole('radio', { name: 'Opción 2' })[0])
    expect(screen.getByText('1 de 2 contestados')).toBeTruthy()
  })
})
