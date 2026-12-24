import { describe, expect, it } from 'vitest'

import { aplicar, cabe, deshacer, historial, mover, primerHueco, redimensionar, rehacer, type Caja } from './acomodo'

const caja = (id: string, x = 0, y = 0, w = 2, h = 2): Caja => ({ id, x, y, w, h })

describe('acomodo', () => {
  const a = caja('a', 0, 0, 4, 2)
  const b = caja('b', 4, 0, 4, 2)

  it('cabe: sin encimarse ni salirse; la caja no choca consigo misma', () => {
    expect(cabe([a, b], caja('c', 8, 0, 4, 2))).toBe(true)
    expect(cabe([a, b], caja('c', 7, 0, 4, 2))).toBe(false)
    expect(cabe([a, b], caja('c', 10, 0, 4, 2))).toBe(false)
    expect(cabe([a, b], caja('c', -1, 0, 2, 2))).toBe(false)
    expect(cabe([a, b], { ...a, x: 1 })).toBe(false)
    expect(cabe([a, b], { ...a, y: 1 })).toBe(true)
  })

  it('mover: se queda dentro de la cuadrícula', () => {
    expect(mover(a, 3, 1)).toEqual(caja('a', 3, 1, 4, 2))
    expect(mover(a, -5, -5)).toEqual(a)
    expect(mover(a, 20, 0)).toEqual(caja('a', 8, 0, 4, 2))
    // Ni por abajo: Inicio mide una pantalla.
    expect(mover(a, 0, 20)).toEqual(caja('a', 0, 10, 4, 2))
  })

  it('redimensionar desde cada esquina, sin bajar de 2×2', () => {
    const c = caja('c', 4, 4, 4, 4)
    expect(redimensionar(c, 'se', 2, 1)).toEqual(caja('c', 4, 4, 6, 5))
    expect(redimensionar(c, 'nw', -1, -2)).toEqual(caja('c', 3, 2, 5, 6))
    expect(redimensionar(c, 'ne', 1, 1)).toEqual(caja('c', 4, 5, 5, 3))
    expect(redimensionar(c, 'sw', 1, -1)).toEqual(caja('c', 5, 4, 3, 3))
    expect(redimensionar(c, 'se', -9, -9)).toEqual(caja('c', 4, 4, 2, 2))
    expect(redimensionar(c, 'nw', 9, 9)).toEqual(caja('c', 6, 6, 2, 2))
    expect(redimensionar(c, 'ne', 20, -20)).toEqual(caja('c', 4, 0, 8, 8))
    expect(redimensionar(c, 'sw', -20, 20)).toEqual(caja('c', 0, 4, 8, 8))
  })

  it('primerHueco: de arriba abajo y de izquierda a derecha', () => {
    expect(primerHueco([a, b], 'c', 4, 2)).toEqual(caja('c', 8, 0, 4, 2))
    expect(primerHueco([a, b], 'c', 6, 2)).toEqual(caja('c', 0, 2, 6, 2))
    expect(primerHueco([], 'c', 3, 2)).toEqual(caja('c', 0, 0, 3, 2))
  })

  it('deshacer y rehacer; un cambio nuevo borra lo rehacible', () => {
    let h = historial([a])
    h = aplicar(h, [a, b])
    h = aplicar(h, [b])
    expect(deshacer(h).presente).toEqual([a, b])
    expect(deshacer(deshacer(h)).presente).toEqual([a])
    expect(deshacer(deshacer(deshacer(h))).presente).toEqual([a])
    expect(rehacer(deshacer(h)).presente).toEqual([b])
    expect(aplicar(deshacer(h), [a]).futuro).toEqual([])
    expect(rehacer(h)).toBe(h)
  })
})
