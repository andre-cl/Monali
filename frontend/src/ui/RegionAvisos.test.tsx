import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { ApiError } from '../api/client'
import '../i18n'
import i18n from '../i18n'
import { avisar, avisarError, mensajeError } from './avisos'
import { Avisos } from './RegionAvisos'

afterEach(cleanup)

const t = i18n.t.bind(i18n)

describe('mensajeError', () => {
  it('usa el detalle del servidor, el texto de sin conexión o el genérico', () => {
    expect(mensajeError(new ApiError(409, { detail: 'Ese horario está ocupado.' }), t)).toBe('Ese horario está ocupado.')
    expect(mensajeError(new ApiError(0, { code: 'sin_conexion' }), t)).toBe(t('mensajes.sinConexion'))
    expect(mensajeError(new ApiError(500, {}), t)).toBe(t('app.error'))
    expect(mensajeError(new Error('x'), t)).toBe(t('app.error'))
  })
})

describe('Avisos', () => {
  it('pinta el de éxito y el de error con su clase, y el botón cerrar lo quita', () => {
    render(<Avisos />)
    act(() => {
      avisar('Cita creada')
      avisarError('No se pudo guardar')
    })
    expect(screen.getByText('Cita creada').closest('.toast')).toHaveProperty('className', expect.stringContaining('toast-exito'))
    expect(screen.getByText('No se pudo guardar').closest('.toast')).toHaveProperty('className', expect.stringContaining('toast-error'))
    act(() => {
      fireEvent.click(screen.getAllByRole('button', { name: t('app.cerrar') })[0])
    })
    expect(screen.queryAllByRole('button', { name: t('app.cerrar') })).toHaveLength(1)
  })

  it('un campo obligatorio vacío al enviar avisa cuál falta, una sola vez', () => {
    render(
      <>
        <Avisos />
        <form>
          <label htmlFor="n">Nombre</label>
          <input id="n" required />
          <label htmlFor="a">Apellido</label>
          <input id="a" required />
        </form>
      </>,
    )
    act(() => {
      document.querySelector('form')!.checkValidity()
    })
    expect(screen.getByText(t('mensajes.faltaCampo', { campo: 'Nombre' }))).toBeTruthy()
    expect(screen.queryByText(t('mensajes.faltaCampo', { campo: 'Apellido' }))).toBeNull()
  })

  it('un error de la API que nadie atrapó se avisa', () => {
    render(<Avisos />)
    act(() => {
      const e = new Event('unhandledrejection') as Event & { reason: unknown }
      e.reason = new ApiError(0, { code: 'sin_conexion' })
      window.dispatchEvent(e)
    })
    expect(screen.getByText(t('mensajes.sinConexion'))).toBeTruthy()
  })
})
