/**
 * IA en E2E por la ruta directa (fase 13d): el navegador habla con un proveedor local
 * compatible con OpenAI (Ollama con OLLAMA_ORIGINS) sin pasar por el servidor. Sin llave y sin
 * herramientas: el servidor solo ofrece esta ruta si el proveedor no tiene llave.
 */

// Igual que wrap() en backend/apps/ai/prompts.py: solo vale el par de delimitadores de aquí.
const DELIMITADOR = /<\s*\/?\s*expediente\s*>/gi

export function envolver(texto: string): string {
  return `<expediente>\n${texto.replace(DELIMITADOR, '')}\n</expediente>`
}

export async function chatDirecto(directo: { base_url: string; modelo: string }, sistema: string, texto: string): Promise<string> {
  const res = await fetch(`${directo.base_url.replace(/\/$/, '')}/chat/completions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'omit', // otro origen: nunca la cookie de sesión de Monali
    body: JSON.stringify({
      model: directo.modelo,
      messages: [
        { role: 'system', content: sistema },
        { role: 'user', content: envolver(texto) },
      ],
      temperature: 0.2,
      stream: false,
    }),
  })
  if (!res.ok) throw new Error(`IA local: ${res.status}`)
  const data = (await res.json()) as { choices?: { message?: { content?: string } }[] }
  const contenido = data.choices?.[0]?.message?.content
  if (typeof contenido !== 'string') throw new Error('IA local: respuesta inesperada')
  return contenido
}
