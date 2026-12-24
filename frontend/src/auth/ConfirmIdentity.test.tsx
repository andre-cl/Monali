import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { ConfirmIdentity } from './ConfirmIdentity'

afterEach(cleanup)

describe('confirmar nombre y cédula', () => {
  it('muestra los datos, avisa que no cambian y deja confirmar o modificar', () => {
    const confirm = vi.fn()
    const edit = vi.fn()
    render(<ConfirmIdentity nombre="Ana Ruiz" cedula="1234567" onConfirm={confirm} onEdit={edit} />)
    expect(screen.getByText(/no se podrán cambiar después/)).toBeTruthy()
    expect(screen.getByText('Ana Ruiz')).toBeTruthy()
    expect(screen.getByText('1234567')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Modificar' }))
    expect(edit).toHaveBeenCalledOnce()
    fireEvent.click(screen.getByRole('button', { name: 'Son correctos' }))
    expect(confirm).toHaveBeenCalledOnce()
  })

  it('dice si no hay cédula y puede mostrar el grado', () => {
    const { rerender } = render(<ConfirmIdentity nombre="Rita" cedula="" onConfirm={vi.fn()} onEdit={vi.fn()} />)
    expect(screen.getByText('Sin cédula')).toBeTruthy()
    rerender(<ConfirmIdentity cedula="7654321" grado="maestria" onConfirm={vi.fn()} onEdit={vi.fn()} busy />)
    expect(screen.getByText('Maestría')).toBeTruthy()
    expect(screen.queryByText('Nombre completo')).toBeNull()
    expect(screen.getByRole('button', { name: 'Son correctos' })).toHaveProperty('disabled', true)
  })
})
