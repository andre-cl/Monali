/** El modelo del constructor de pruebas (fase 8d): edita la misma definición que el YAML. */
import type { AssessmentDefinition, AssessmentItem } from './score'

/** Para editar, cada pregunta lleva sus propias opciones (como en un formulario): las comunes se
 * copian a las preguntas que las usaban. Califica igual y no hay dos lugares donde editarlas. */
export function fromDefinition(d: AssessmentDefinition): AssessmentDefinition {
  const { opciones, ...rest } = structuredClone(d)
  return {
    ...rest,
    reactivos: rest.reactivos.map((r) => ((r.tipo ?? 'opcion') === 'opcion' && !r.opciones && opciones ? { ...r, opciones } : r)),
  }
}

export const nextId = (prefix: string, taken: string[]) => {
  let n = 1
  while (taken.includes(`${prefix}${n}`)) n++
  return `${prefix}${n}`
}

export function addItem(d: AssessmentDefinition): AssessmentDefinition {
  const item: AssessmentItem = {
    id: nextId('p', d.reactivos.map((r) => r.id)),
    texto: '',
    opciones: [
      { valor: 0, etiqueta: '' },
      { valor: 1, etiqueta: '' },
    ],
  }
  return { ...d, reactivos: [...d.reactivos, item] }
}

export const newScaleId = (d: AssessmentDefinition) => nextId('e', (d.escalas ?? []).map((s) => s.id))

/** Lo que se manda: sin listas ni textos opcionales vacíos (el esquema los rechaza) y las casillas
 * numeradas 1..n (sus valores no se califican, solo las distinguen). */
export function forSave(d: AssessmentDefinition): AssessmentDefinition {
  const out = structuredClone(d)
  for (const k of ['descripcion', 'instrucciones'] as const) if (!out[k]) delete out[k]
  if (!out.escalas?.length) delete out.escalas
  if (!out.alertas?.length) delete out.alertas
  for (const r of out.reactivos) {
    if (r.tipo === 'texto') delete r.opciones
    if (r.tipo === 'texto' || r.tipo === 'casillas') delete r.invertido
    if (r.tipo === 'casillas') r.opciones = (r.opciones ?? []).map((o, i) => ({ ...o, valor: i + 1 }))
  }
  return out
}

/** Clave legible y casi seguro única: del nombre, sin acentos, y 4 caracteres al azar. */
export function newKey(nombre: string): string {
  const slug = nombre
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^[^a-z]+|_+$/g, '')
    .slice(0, 30)
    .replace(/_+$/, '')
  const suffix = Array.from(crypto.getRandomValues(new Uint8Array(2)), (b) => b.toString(16).padStart(2, '0')).join('')
  return `${slug || 'prueba'}_${suffix}`
}

type Text = string | Record<string, string> | undefined

/** Al editar un texto que viene por idioma ({es, en}, como en las incluidas), cambia solo el de la
 * interfaz: la misma regla con que se muestra (pickLabel, notes/label.ts). */
export function setText(old: Text, value: string, language: string): string | Record<string, string> {
  if (typeof old !== 'object') return value
  return { ...old, [language.startsWith('es') ? 'es' : 'en']: value }
}
