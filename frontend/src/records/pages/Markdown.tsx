import { renderMarkdown } from '../../notes/markdown'

/** Markdown clínico sanitizado al mostrar (frontend/src/notes/markdown.ts, 40 vectores XSS). */
export function Markdown({ source }: { source: string }) {
  // Seguro: renderMarkdown pasa por markdown-it sin HTML y por DOMPurify.
  return <div className="markdown" dangerouslySetInnerHTML={{ __html: renderMarkdown(source) }} />
}
