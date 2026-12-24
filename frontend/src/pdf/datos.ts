/**
 * Lo ya descifrado en el navegador -> datos.json para las plantillas Typst.
 * Aquí se traduce y se da formato a todo; la plantilla solo acomoda en la página.
 */
import type { TOptions } from 'i18next'

import i18n from '../i18n'
import { pickLabel } from '../notes/label'
import { fullName, type Patient } from '../patients/types'
import type { NoteContent, NoteOut, TemplateDefinition, TemplateField } from '../records/client'
import type { ReciboOut } from '../agenda/pagos'
import { formatDate, formatDateTime } from '../ui/format'
import { arbol, type Nodo } from './arbol'

export type Tipo = 'nota' | 'expediente' | 'resumen' | 'recibo'

export interface NotaAbierta {
  nota: NoteOut
  contenido: NoteContent
  definicion: TemplateDefinition
  firma: 'ok' | 'sin' | 'mala'
  anexos: { fecha: string; texto: string }[]
}

export interface Entrada {
  tipo: Tipo
  organizacion: string
  yo: { nombre: string; cedula: string }
  pacientes: Patient[]
  secciones: Record<string, Record<string, unknown>>
  notas: NotaAbierta[] // firmadas, de la más antigua a la más reciente
  ahora: string
}

type Bloque = { t: 'md'; arbol: Nodo[] } | { t: 'lista'; items: string[] } | { t: 'filas'; filas: [string, string][] }
type Campo = { etiqueta: string; arbol: Nodo[] } | { etiqueta: string; texto: string }

export interface Datos {
  tipo: Tipo
  idioma: 'es' | 'en'
  titulo: string
  generado: string
  organizacion: string
  profesionista: { nombre: string; cedula: string }
  textos: Record<string, string>
  pacientes: { nombre: string; filas: [string, string][] }[]
  secciones: { titulo: string; bloques: Bloque[] }[]
  notas: { titulo: string; meta: string[]; sha256: string | null; campos: Campo[]; anexos: { titulo: string; arbol: Nodo[] }[] }[]
  indice: { fecha: string; plantilla: string; firma: string }[]
}

// Orden de la ficha clínica en la pantalla del expediente; el resumen solo lleva lo vigente.
const SECCIONES: Record<Tipo, string[]> = {
  nota: [],
  expediente: ['historia', 'diagnosticos', 'medicacion', 'consentimientos', 'contactos_emergencia'],
  resumen: ['diagnosticos', 'medicacion'],
  recibo: [],
}

const t = (key: string, options: TOptions = {}) => i18n.t(key, options)
const lleno = (v: unknown) => v !== null && v !== undefined && v !== ''

function filasPaciente(p: Patient): [string, string][] {
  const filas: [string, unknown][] = [
    [t('pacientes.campos.fecha_nacimiento'), p.fecha_nacimiento ? formatDate(p.fecha_nacimiento) : ''],
    [t('pacientes.campos.sexo'), p.sexo ? t(`pacientes.sexos.${p.sexo}`) : ''],
    [t('pacientes.campos.telefono'), p.telefono],
    [t('pacientes.campos.email'), p.email],
    [t('pacientes.campos.domicilio'), p.domicilio],
    ...Object.entries(p.pais ?? {}).map(([k, v]): [string, unknown] => [t(`pacientes.campos.${k}`, { defaultValue: k }), v]),
  ]
  return filas.filter(([, v]) => lleno(v)).map(([k, v]) => [k, String(v)])
}

function bloques(seccion: string, data: Record<string, unknown>): Bloque[] {
  const out: Bloque[] = []
  if (seccion === 'diagnosticos') {
    const lista = (data.diagnosticos as { codigo: string; descripcion: string }[] | undefined) ?? []
    if (lista.length) out.push({ t: 'lista', items: lista.map((d) => `${d.codigo} ${d.descripcion}`) })
  }
  if (typeof data.texto === 'string') {
    if (data.texto.trim()) out.push({ t: 'md', arbol: arbol(data.texto) })
  } else if (seccion !== 'diagnosticos') {
    // Lo escrito con otra forma (consentimientos, seed): cada campo con su nombre, como en pantalla.
    const filas = Object.entries(data).filter(([, v]) => lleno(v))
    if (filas.length) out.push({ t: 'filas', filas: filas.map(([k, v]) => [k, typeof v === 'string' ? v : JSON.stringify(v)]) })
  }
  return out
}

function valor(campo: TemplateField, v: unknown, lang: string): string {
  switch (campo.tipo) {
    case 'si_no':
      return t(v ? 'nota.si' : 'nota.no')
    case 'seleccion':
      return pickLabel(campo.opciones?.find((o) => o.valor === v)?.etiqueta ?? String(v), lang)
    case 'escala':
      return `${String(v)} / ${campo.max ?? ''}`
    case 'fecha':
      return formatDate(String(v))
    default:
      return String(v)
  }
}

// `markdown`: el texto enriquecido sale tal cual (ya es Markdown) en vez de su árbol para Typst.
function campos(n: NotaAbierta, lang: string, markdown = false): Campo[] {
  return n.definicion.campos.flatMap((campo): Campo[] => {
    const v = n.contenido.campos[campo.id]
    if (!lleno(v) || (typeof v === 'string' && !v.trim())) return []
    const etiqueta = pickLabel(campo.etiqueta, lang)
    if (campo.tipo === 'texto_enriquecido') return [markdown ? { etiqueta, texto: String(v) } : { etiqueta, arbol: arbol(String(v)) }]
    const texto = valor(campo, v, lang)
    return [{ etiqueta, texto: n.contenido.alertas.includes(campo.id) ? t('nota.valorConAlerta', { valor: texto }) : texto }]
  })
}

const autor = (n: NoteOut) => (n.autor_cedula ? `${n.autor_nombre} · ${t('pdf.cedula')} ${n.autor_cedula}` : n.autor_nombre)

export function construir(e: Entrada): Datos {
  const lang = i18n.language
  const nota = e.tipo === 'nota' ? e.notas[0] : undefined
  return {
    tipo: e.tipo,
    idioma: lang.startsWith('en') ? 'en' : 'es',
    titulo: t(`pdf.titulo.${e.tipo}`),
    generado: t('pdf.generado', { fecha: formatDateTime(e.ahora) }),
    organizacion: e.organizacion,
    // La nota sola lleva arriba a quien la firmó; lo demás, a quien lo genera.
    profesionista: nota ? { nombre: nota.nota.autor_nombre, cedula: nota.nota.autor_cedula } : e.yo,
    textos: {
      leyenda: t('pdf.leyenda'),
      pagina: t('pdf.pagina'),
      de: t('pdf.de'),
      hash: t('pdf.hash'),
      cedula: t('pdf.cedula'),
      anexos: t('nota.anexos'),
      notas: t('expediente.pestanas.notas'),
      fecha: t('pdf.fecha'),
      plantilla: t('nota.plantilla'),
      firma: t('pdf.firma.titulo'),
    },
    pacientes: e.pacientes.map((p) => ({ nombre: fullName(p), filas: filasPaciente(p) })),
    secciones: SECCIONES[e.tipo]
      .filter((s) => e.secciones[s])
      .map((s) => ({ titulo: t(`expediente.pestanas.${s}`), bloques: bloques(s, e.secciones[s]) }))
      .filter((s) => s.bloques.length > 0),
    notas: e.tipo === 'resumen' ? [] : e.notas.map((n) => ({
      titulo: pickLabel(n.definicion.nombre, lang),
      meta: [formatDateTime(n.nota.fecha_firma ?? n.nota.creada), autor(n.nota), t(`pdf.firma.${n.firma}`)],
      sha256: n.nota.sha256,
      campos: campos(n, lang),
      anexos: n.anexos.map((a) => ({ titulo: t('pdf.anexo', { fecha: formatDateTime(a.fecha) }), arbol: arbol(a.texto) })),
    })),
    indice: e.tipo !== 'resumen' ? [] : e.notas.map((n) => ({
      fecha: formatDateTime(n.nota.fecha_firma ?? n.nota.creada),
      plantilla: pickLabel(n.definicion.nombre, lang),
      firma: t(`pdf.firma.${n.firma}`),
    })),
  }
}

/** Una nota en Markdown para la copia abierta (fase 12a): lo mismo que su PDF, en texto. */
export function notaMarkdown(n: NotaAbierta): string {
  const lang = i18n.language
  const meta = [formatDateTime(n.nota.fecha_firma ?? n.nota.creada), autor(n.nota), t(`pdf.firma.${n.firma}`)]
  const partes = [`# ${pickLabel(n.definicion.nombre, lang)}`, meta.join(' · ')]
  if (n.nota.sha256) partes.push(`${t('pdf.hash')}: \`${n.nota.sha256}\``)
  for (const c of campos(n, lang, true)) if ('texto' in c) partes.push(`## ${c.etiqueta}`, c.texto)
  for (const a of n.anexos) partes.push(`## ${t('pdf.anexo', { fecha: formatDateTime(a.fecha) })}`, a.texto)
  return partes.join('\n\n') + '\n'
}

/** Nombre del archivo: sin datos del paciente, por si se queda en Descargas. */
export const nombreArchivo = (tipo: Tipo, ahora: string) => `${t(`pdf.archivo.${tipo}`)}-${ahora.slice(0, 10)}.pdf`

/** Recibo de un anticipo o pago (fase 10f): solo datos administrativos, sin nada clínico. */
export interface ReciboEntrada {
  organizacion: string
  yo: { nombre: string; cedula: string }
  recibo: ReciboOut
  ahora: string
}

export function construirRecibo(e: ReciboEntrada): Datos {
  const r = e.recibo
  const lang = i18n.language
  const filas: [string, string][] = [
    [t('pdf.recibo.numero'), String(r.numero)],
    [t('pdf.recibo.concepto'), r.concepto],
    [t('pdf.recibo.cita'), formatDateTime(r.cita)],
    [t('pdf.recibo.tipo'), t(`pagos.tipos.${r.tipo}`)],
    [t('pdf.recibo.metodo'), t(`pagos.metodos.${r.metodo}`)],
    [t('pdf.recibo.fecha'), formatDateTime(r.fecha)],
    [t('pdf.recibo.monto'), `${r.monto} ${r.moneda}`],
  ]
  return {
    tipo: 'recibo',
    idioma: lang.startsWith('en') ? 'en' : 'es',
    titulo: t('pdf.titulo.recibo'),
    generado: t('pdf.generado', { fecha: formatDateTime(e.ahora) }),
    organizacion: e.organizacion,
    profesionista: e.yo,
    textos: {
      leyenda: t('pdf.leyenda'),
      pagina: t('pdf.pagina'),
      de: t('pdf.de'),
      hash: '',
      cedula: t('pdf.cedula'),
      anexos: '',
      notas: '',
      fecha: '',
      plantilla: '',
      firma: '',
      fiscal: t('pdf.recibo.noFiscal'),
      anulado: r.anulado ? t('pdf.recibo.anulado') : '',
    },
    pacientes: [{ nombre: r.paciente, filas }],
    secciones: [],
    notas: [],
    indice: [],
  }
}
