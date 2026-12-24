/**
 * Texto enriquecido de las notas: se guarda como Markdown (CommonMark) DENTRO del sobre cifrado
 * y se sanitiza AL MOSTRARLO. El servidor no ve el texto, así que no puede limpiarlo;
 * y un cliente modificado podría guardar cualquier cosa, por eso se limpia siempre al leer.
 *
 * Dos capas:
 * 1. markdown-it con `html: false`: el HTML escrito se muestra como texto y sus enlaces
 *    rechazan javascript:, vbscript:, file: y data:.
 * 2. DOMPurify con una lista corta de etiquetas y atributos permitidos.
 *
 * Sin imágenes: una imagen externa haría una petición a internet al abrir la nota (regla 7).
 * Los archivos van como adjuntos cifrados.
 */
import DOMPurify from 'dompurify'

import { md } from './md'

const ALLOWED_TAGS = [
  'p', 'br', 'hr', 'strong', 'em', 's', 'code', 'pre', 'blockquote',
  'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
  'table', 'thead', 'tbody', 'tr', 'th', 'td', 'a',
]

const purifier = DOMPurify()
purifier.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A') {
    node.setAttribute('rel', 'noopener noreferrer')
    node.setAttribute('target', '_blank')
  }
})

export function renderMarkdown(source: string): string {
  return purifier.sanitize(md.render(source), {
    ALLOWED_TAGS,
    ALLOWED_ATTR: ['href', 'title', 'rel', 'target'],
    ALLOWED_URI_REGEXP: /^(?:https?:|mailto:)/i,
  })
}
