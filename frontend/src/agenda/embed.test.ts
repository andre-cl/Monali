import { beforeAll, describe, expect, it } from 'vitest'

import widget from '../../public/monali-booking.js?raw'
import { color } from './embed'

describe('color del sitio que incrusta', () => {
  it('solo acepta hexadecimal de 6 dígitos', () => {
    expect(color('?color=%23123abc')).toBe('#123abc')
    expect(color('?color=123ABC')).toBe('#123ABC')
    expect(color('?color=red')).toBeNull()
    expect(color('?color=%23123abc;background:url(x)')).toBeNull()
    expect(color('')).toBeNull()
  })
})

describe('<monali-booking>', () => {
  beforeAll(() => {
    // El widget es JS plano en public/ (sin build): se evalúa como lo haría el navegador.
    new Function(widget)()
  })

  const mount = () => {
    const el = document.createElement('monali-booking')
    el.setAttribute('direccion', 'mi consultorio')
    el.setAttribute('color', '#123abc')
    document.body.append(el)
    return el.shadowRoot!.querySelector('iframe')!
  }
  const send = (frame: HTMLIFrameElement, data: unknown, origin = location.origin, source: Window | null = frame.contentWindow) =>
    window.dispatchEvent(new MessageEvent('message', { data, origin, source }))

  it('pone un iframe a la página de reservas', () => {
    const url = new URL(mount().src)
    expect(url.pathname).toBe('/r/mi%20consultorio')
    expect(url.searchParams.get('color')).toBe('#123abc')
  })

  it('crece y toma el título solo con mensajes de su propio iframe', () => {
    const frame = mount()
    send(frame, { monali: 'reserva', alto: 900, titulo: 'Malo' }, 'http://localhost:9')
    send(frame, { monali: 'reserva', alto: 900, titulo: 'Malo' }, location.origin, window)
    expect(frame.style.height).toBe('40rem')
    send(frame, { monali: 'reserva', alto: 900.4, titulo: 'Pedir una cita' })
    expect(frame.style.height).toBe('901px')
    expect(frame.title).toBe('Pedir una cita')
  })

  it('deja de escuchar al quitarlo de la página', () => {
    const frame = mount()
    const el = frame.getRootNode() as ShadowRoot
    el.host.remove()
    send(frame, { monali: 'reserva', alto: 900, titulo: 'x' })
    expect(frame.style.height).toBe('40rem')
  })
})
