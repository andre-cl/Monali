// @vitest-environment node
import { describe, expect, it } from 'vitest'

import './sinEval'

describe('Function("return this") sin evaluar código (CSP sin unsafe-eval)', () => {
  it('esa cadena devuelve el objeto global, llamada o con new', () => {
     
    expect(Function('return this')()).toBe(globalThis)
     
    expect(new Function('return this')()).toBe(globalThis)
  })

  it('los stubs de Typst salen de la lista, no de evaluar', () => {
    expect(Function('return 0')()).toBe(0)
    expect(Function('path', 'return path')('x')).toBe('x')
    expect(() => Function("throw new Error('Dummy Registry, please initialize compiler with withPackageRegistry()')")()).toThrow('Dummy Registry')
  })

  it('cualquier otra cadena sigue yendo al Function de siempre', () => {
     
    expect(Function('return 2 + 3')()).toBe(5)
    expect((() => 1) instanceof Function).toBe(true)
  })
})
