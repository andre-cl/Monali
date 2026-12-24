import { describe, expect, it } from 'vitest'

import { arbol } from './arbol'

describe('arbol: Markdown a datos para la plantilla Typst', () => {
  it('párrafos, negritas, cursivas y saltos', () => {
    expect(arbol('Hola **mucho** y _poco_\notra línea')).toEqual([
      { t: 'paragraph', c: [{ t: 'text', v: 'Hola ' }, { t: 'strong', c: [{ t: 'text', v: 'mucho' }] }, { t: 'text', v: ' y ' }, { t: 'em', c: [{ t: 'text', v: 'poco' }] }, { t: 'space' }, { t: 'text', v: 'otra línea' }] },
    ])
  })

  it('títulos con su nivel y listas compactas sin párrafo de más', () => {
    expect(arbol('## Plan\n\n- uno\n- dos')).toEqual([
      { t: 'heading', n: 2, c: [{ t: 'text', v: 'Plan' }] },
      { t: 'bullet_list', c: [{ t: 'list_item', c: [{ t: 'text', v: 'uno' }] }, { t: 'list_item', c: [{ t: 'text', v: 'dos' }] }] },
    ])
  })

  it('listas numeradas conservan su inicio', () => {
    expect(arbol('3. tres\n4. cuatro')[0]).toMatchObject({ t: 'ordered_list', n: 3 })
  })

  it('código, citas, tablas y línea', () => {
    const nodes = arbol('`x`\n\n> cita\n\n---\n\n| a | b |\n|---|---|\n| 1 | 2 |')
    expect(nodes.map((n) => n.t)).toEqual(['paragraph', 'blockquote', 'hr', 'table'])
    expect(nodes[0].c).toEqual([{ t: 'code', v: 'x' }])
  })

  // El texto viaja como dato, nunca como marcado: la plantilla lo pone tal cual.
  it('lo que parece código Typst queda como texto', () => {
    const evil = '#read("/etc/passwd") #import "@preview/x:1.0": * $x$ <a> @b // c /* d */'
    expect(arbol(evil)).toEqual([{ t: 'paragraph', c: [{ t: 'text', v: evil }] }])
  })

  it('HTML se muestra como texto y los enlaces conservan solo su texto', () => {
    expect(arbol('<b>x</b> [sitio](https://ejemplo)')).toEqual([
      { t: 'paragraph', c: [{ t: 'text', v: '<b>x</b> ' }, { t: 'link', c: [{ t: 'text', v: 'sitio' }] }] },
    ])
  })

  it('vacío no produce nada', () => {
    expect(arbol('')).toEqual([])
    expect(arbol('   \n')).toEqual([])
  })
})
