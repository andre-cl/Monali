import MarkdownIt from 'markdown-it'

/** Un solo intérprete de Markdown para pantalla (markdown.ts) y PDF (pdf/arbol.ts): sin HTML
 * ni imágenes (una imagen externa haría una petición a internet, regla 7). */
export const md = new MarkdownIt({ html: false, linkify: true }).disable(['image'])
