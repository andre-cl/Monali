/**
 * Quita datos identificables antes de enviar texto a la IA en modo E2E (fase 13b).
 * Repite las reglas de backend/apps/ai/deid.py (patrones del país, correo y nombres conocidos);
 * spec/deid-vectors.json comprueba que ambos dan lo mismo. Sin NER: por eso el terapeuta revisa
 * la vista previa antes de enviar. El mapa vive solo en memoria del navegador.
 */

export const CORREO = '[\\w.+-]+@[\\w-]+(?:\\.[\\w-]+)+'
const PARTICULAS = new Set(['del', 'las', 'los'])
const VARIANTES: Record<string, string> = { a: 'aáàäâ', e: 'eéèëê', i: 'iíìïî', o: 'oóòöô', u: 'uúùüû', n: 'nñ' }

export type Mapa = Record<string, string>
type Tramo = { inicio: number; fin: number; tipo: string }

function regexNombre(nombre: string): string {
  const base = nombre.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '')
  return [...base]
    .map((c) => (VARIANTES[c] ? `[${VARIANTES[c]}]` : c.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))
    .join('')
}

function terminosNombre(nombres: string[]): string[] {
  return nombres.flatMap((n) => {
    const palabras = n.split(/\s+/).filter(Boolean)
    return [palabras.join(' '), ...palabras.filter((p) => p.length >= 3 && !PARTICULAS.has(p.toLowerCase()))]
  }).filter(Boolean)
}

function tramos(texto: string, patrones: Record<string, string>, nombres: string[]): Tramo[] {
  const reglas: [string, RegExp][] = [
    ...Object.entries({ ...patrones, CORREO }).map(([t, rx]): [string, RegExp] => [t, new RegExp(rx, 'gi')]),
    // \w de JavaScript no conoce acentos; \p{L} sí (Python ya lo hace con \w).
    ...terminosNombre(nombres).map((t): [string, RegExp] => [
      'PERSONA',
      new RegExp(`(?<![\\p{L}\\p{N}_])${regexNombre(t)}(?![\\p{L}\\p{N}_])`, 'giu'),
    ]),
  ]
  return reglas.flatMap(([tipo, rx]) =>
    [...texto.matchAll(rx)]
      .filter((m) => m[0].length > 0)
      .map((m) => ({ inicio: m.index, fin: m.index + m[0].length, tipo })),
  )
}

export function desidentificar(
  texto: string,
  { patrones, nombres }: { patrones: Record<string, string>; nombres: string[] },
): { texto: string; mapa: Mapa } {
  const etiquetas = new Map<string, string>()
  const cuentas: Record<string, number> = {}
  const mapa: Mapa = {}
  let salida = ''
  let pos = 0
  const orden = tramos(texto, patrones, nombres).sort((a, b) => a.inicio - b.inicio || b.fin - a.fin)
  for (const t of orden) {
    if (t.inicio < pos) continue
    const valor = texto.slice(t.inicio, t.fin)
    const clave = `${t.tipo}\u0000${valor}`
    let etiqueta = etiquetas.get(clave)
    if (!etiqueta) {
      cuentas[t.tipo] = (cuentas[t.tipo] ?? 0) + 1
      etiqueta = `[${t.tipo}_${cuentas[t.tipo]}]`
      etiquetas.set(clave, etiqueta)
      mapa[etiqueta] = valor
    }
    salida += texto.slice(pos, t.inicio) + etiqueta
    pos = t.fin
  }
  return { texto: salida + texto.slice(pos), mapa }
}

export function reidentificar(texto: string, mapa: Mapa): string {
  return texto.replace(/\[[A-Z]+_\d+\]/g, (etiqueta) => mapa[etiqueta] ?? etiqueta)
}
