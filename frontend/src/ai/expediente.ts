/**
 * Lo descifrado del expediente -> el texto que se desidentifica y, tras la vista previa, se manda
 * a la IA (fase 13c). Solo la ficha vigente y las notas firmadas.
 */
import i18n from '../i18n'

export type Funcion = 'tldr' | 'historial' | 'pregunta' | 'temas' | 'resumen'

export const LIMITE = 60_000 // caracteres; el servidor acepta hasta 100 000 y un modelo local tiene poco contexto
const FICHA = ['historia', 'diagnosticos', 'medicacion']
const NOTAS_TLDR = 5

function seccion(id: string, data: Record<string, unknown>): string {
  // Diagnósticos u otra forma: JSON, que el modelo lee bien.
  const cuerpo = typeof data.texto === 'string' && id !== 'diagnosticos' ? data.texto : JSON.stringify(data)
  return `# ${i18n.t(`expediente.pestanas.${id}`)}\n\n${cuerpo}`
}

/** `notas` en Markdown, de la más antigua a la más reciente. Si no cabe, salen primero las más antiguas. */
export function armarTexto(funcion: Funcion, secciones: Record<string, Record<string, unknown>>, notas: string[], pregunta = ''): string {
  const cabeza = [pregunta.trim(), ...FICHA.filter((s) => secciones[s]).map((s) => seccion(s, secciones[s]))].filter(Boolean)
  let cuerpo = funcion === 'tldr' ? notas.slice(-NOTAS_TLDR) : [...notas]
  const unir = () => [...cabeza, ...cuerpo].join('\n\n')
  while (cuerpo.length && unir().length > LIMITE) cuerpo = cuerpo.slice(1)
  return unir().slice(0, LIMITE)
}
