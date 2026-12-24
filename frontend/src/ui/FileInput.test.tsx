import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { FileInput } from './forms'

describe('FileInput', () => {
  afterEach(cleanup)

  it('botón y «sin archivo» en el idioma de la interfaz; el input conserva su etiqueta', () => {
    render(
      <>
        <label htmlFor="logo">Logo</label>
        <FileInput id="logo" accept="image/png" />
      </>,
    )
    expect(screen.getByText('Elegir archivo')).toBeTruthy()
    expect(screen.getByText('Ningún archivo elegido')).toBeTruthy()
    expect((screen.getByLabelText('Logo') as HTMLInputElement).type).toBe('file')
  })

  it('muestra los nombres elegidos y avisa al que lo usa', () => {
    const onChange = vi.fn()
    render(<FileInput id="pdfs" aria-label="PDF" multiple onChange={onChange} />)
    const files = [new File(['a'], 'uno.pdf'), new File(['b'], 'dos.pdf')]
    fireEvent.change(screen.getByLabelText('PDF'), { target: { files } })
    expect(screen.getByText('uno.pdf, dos.pdf')).toBeTruthy()
    expect(onChange).toHaveBeenCalledOnce()
  })
})
