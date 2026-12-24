import { describe, expect, it } from 'vitest'

import vectors from '../../../spec/xss-vectors.json'
import { fillConsent } from '../records/client'
import { renderMarkdown } from './markdown'

const ALLOWED_PROTOCOLS = /^(https?:|mailto:)/i

/** Revisa el HTML ya renderizado con el DOM real (jsdom), no con expresiones regulares. */
function dangers(html: string): string[] {
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html')
  const found: string[] = []
  for (const el of Array.from(doc.body.querySelectorAll('*'))) {
    const tag = el.tagName.toLowerCase()
    if (['script', 'iframe', 'object', 'embed', 'style', 'svg', 'math', 'form', 'base', 'meta', 'link', 'img', 'input', 'video'].includes(tag)) {
      found.push(`<${tag}>`)
    }
    for (const attr of Array.from(el.attributes)) {
      if (attr.name.startsWith('on') || attr.name === 'style' || attr.name === 'srcdoc') found.push(attr.name)
      if (['href', 'src', 'xlink:href', 'action', 'poster'].includes(attr.name) && !ALLOWED_PROTOCOLS.test(attr.value)) {
        found.push(`${attr.name}=${attr.value}`)
      }
    }
  }
  return found
}

describe('Markdown de las notas: sanitizado al mostrar', () => {
  it('hay al menos 30 ataques en spec/xss-vectors.json', () => {
    expect(vectors.length).toBeGreaterThanOrEqual(30)
  })

  it.each(vectors)('$name', ({ markdown }) => {
    expect(dangers(renderMarkdown(markdown))).toEqual([])
  })

  // Puerta de la fase 9b: el ataque en la plantilla de consentimiento o en el nombre que la llena.
  it.each(vectors)('consentimiento: $name', ({ markdown }) => {
    const template = `${markdown}\n\nYo, {{paciente}}, acepto.`
    expect(dangers(renderMarkdown(fillConsent(template, { paciente: 'Ana' })))).toEqual([])
    expect(dangers(renderMarkdown(fillConsent('Yo, {{paciente}}, acepto.', { paciente: markdown })))).toEqual([])
  })

  it('el detector sí encuentra ataques en HTML sin limpiar', () => {
    expect(dangers('<img src=x onerror=alert(1)><a href="javascript:x">a</a>')).toEqual([
      '<img>',
      'src=x',
      'onerror',
      'href=javascript:x',
    ])
  })

  it('conserva el formato clínico normal', () => {
    const html = renderMarkdown('**Ánimo** _estable_\n\n- uno\n- dos\n\n[escribir](mailto:ana@ejemplo.mx)')
    expect(html).toContain('<strong>Ánimo</strong>')
    expect(html).toContain('<em>estable</em>')
    expect(html).toContain('<li>uno</li>')
    expect(html).toContain('href="mailto:ana@ejemplo.mx"')
    expect(html).toContain('rel="noopener noreferrer"')
  })

  it('el código se muestra como texto', () => {
    expect(renderMarkdown('`<b>x</b>`')).toContain('&lt;b&gt;x&lt;/b&gt;')
  })
})
