/**
 * Markdown de una nota -> árbol de datos que la plantilla Typst dibuja.
 *
 * El texto nunca se convierte en marcado Typst: viaja como cadena dentro de datos.json y la
 * plantilla lo inserta como texto. Así nada de lo escrito (#read, #import, $…$) se ejecuta,
 * y no hay una lista de caracteres por escapar que se pueda quedar corta.
 */
import { md } from '../notes/md'

type Token = ReturnType<typeof md.parse>[number]

export interface Nodo {
  t: string
  v?: string
  n?: number
  c?: Nodo[]
}

function build(tokens: Token[], root: Nodo[]): Nodo[] {
  const stack: Nodo[][] = [root]
  for (const tok of tokens) {
    const top = stack[stack.length - 1]
    // En listas compactas markdown-it marca el párrafo como oculto: su texto va directo al punto.
    if (tok.hidden) continue
    if (tok.nesting === 1) {
      const node: Nodo = { t: tok.type.replace(/_open$/, ''), c: [] }
      if (tok.type === 'heading_open') node.n = Number(tok.tag.slice(1))
      if (tok.type === 'ordered_list_open') node.n = Number(tok.attrGet('start') ?? 1)
      top.push(node)
      stack.push(node.c!)
    } else if (tok.nesting === -1) {
      stack.pop()
    } else if (tok.type === 'inline') {
      build(tok.children ?? [], top)
    } else if (tok.type === 'text') {
      if (tok.content) top.push({ t: 'text', v: tok.content })
    } else if (tok.type === 'code_inline') {
      top.push({ t: 'code', v: tok.content })
    } else if (tok.type === 'code_block' || tok.type === 'fence') {
      top.push({ t: 'pre', v: tok.content.replace(/\n$/, '') })
    } else if (tok.type === 'softbreak') {
      top.push({ t: 'space' })
    } else if (tok.type === 'hardbreak') {
      top.push({ t: 'br' })
    } else if (tok.type === 'hr') {
      top.push({ t: 'hr' })
    }
  }
  return root
}

export const arbol = (source: string): Nodo[] => build(md.parse(source, {}), [])
