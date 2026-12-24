/** El modelo del constructor de plantillas de nota: edita la misma definición que el YAML. */
import { nextId } from '../assessments/builder'
import type { TemplateDefinition, TemplateField } from '../records/client'

type Kind = TemplateField['tipo']

export function addField(d: TemplateDefinition): TemplateDefinition {
  const field: TemplateField = { id: nextId('c', d.campos.map((c) => c.id)), tipo: 'texto_corto', etiqueta: '' }
  return { ...d, campos: [...d.campos, field] }
}

export function addOption(f: TemplateField): TemplateField {
  const options = f.opciones ?? []
  return { ...f, opciones: [...options, { valor: nextId('o', options.map((o) => o.valor)), etiqueta: '' }] }
}

/** Cambia el tipo y llena lo que ese tipo exige; lo que sobre lo quita forSave. */
export function retype(f: TemplateField, tipo: Kind): TemplateField {
  const out: TemplateField = { ...f, tipo, alerta: undefined }
  if (tipo === 'escala') {
    out.min ??= 0
    out.max ??= 10
  }
  if (tipo === 'seleccion' && !out.opciones?.length) return addOption(out)
  return out
}

const isNumber = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/** La alerta que vale para el tipo, o nada. */
function cleanAlert(f: TemplateField): TemplateField['alerta'] {
  const a = f.alerta
  if (!a) return undefined
  if (f.tipo === 'si_no') return typeof a.igual === 'boolean' ? { igual: a.igual } : undefined
  if (f.tipo === 'seleccion') return (f.opciones ?? []).some((o) => o.valor === a.igual) ? { igual: a.igual } : undefined
  if (f.tipo === 'escala' || f.tipo === 'numero') {
    const out: TemplateField['alerta'] = {}
    if (isNumber(a.al_menos)) out.al_menos = a.al_menos
    if (isNumber(a.a_lo_mas)) out.a_lo_mas = a.a_lo_mas
    return Object.keys(out).length ? out : undefined
  }
  return undefined
}

/** Lo que se manda: sin textos opcionales vacíos ni propiedades que el esquema no acepta para el tipo. */
export function forSave<T extends TemplateDefinition>(d: T): T {
  const out = structuredClone(d) as T & { descripcion?: unknown }
  if (!out.descripcion) delete out.descripcion
  out.campos = out.campos.map((f) => {
    const c: TemplateField = { ...f, alerta: cleanAlert(f) }
    if (!c.ayuda) delete c.ayuda
    if (!c.obligatorio) delete c.obligatorio
    if (c.tipo !== 'seleccion') delete c.opciones
    if (c.tipo !== 'escala' && c.tipo !== 'numero') {
      delete c.min
      delete c.max
    }
    for (const k of ['min', 'max'] as const) if (!isNumber(c[k])) delete c[k]
    if (!c.alerta) delete c.alerta
    return c
  })
  return out
}
