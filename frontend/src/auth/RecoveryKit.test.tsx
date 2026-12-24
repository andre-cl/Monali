import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { RecoveryKit } from './RecoveryKit'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const renderKit = () => {
  const onDone = vi.fn()
  render(<RecoveryKit email="ana@ejemplo.mx" recoveryText="ABCDEFGH" onDone={onDone} />)
  return onDone
}

describe('kit de recuperación', () => {
  it('copiar no basta: hay que descargar o imprimir antes de confirmar', () => {
    Object.assign(navigator, { clipboard: { writeText: vi.fn(() => Promise.resolve()) } })
    const onDone = renderKit()
    fireEvent.click(screen.getByRole('button', { name: 'Copiar' }))
    expect(screen.getByRole('checkbox')).toHaveProperty('disabled', true)
    expect(screen.getByRole('button', { name: 'Continuar' })).toHaveProperty('disabled', true)
    vi.spyOn(window, 'print').mockImplementation(() => {})
    fireEvent.click(screen.getByRole('button', { name: 'Imprimir' }))
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }))
    expect(onDone).toHaveBeenCalled()
  })

  it('descargar también desbloquea la confirmación', () => {
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:x')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    renderKit()
    fireEvent.click(screen.getByRole('button', { name: 'Descargar como archivo' }))
    expect(screen.getByRole('checkbox')).toHaveProperty('disabled', false)
  })
})
