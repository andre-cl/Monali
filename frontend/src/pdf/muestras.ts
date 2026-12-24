/**
 * Datos sintéticos fijos para los PDF de muestra (regla 1: nada real). Muchas notas de largo
 * variable, para que títulos y tablas caigan en todos los puntos de la página: así la prueba
 * de saltos (backend/tests/pdf) revisa casos reales y no solo el que se nos ocurrió.
 */
import type { Patient } from '../patients/types'
import type { NoteOut, TemplateDefinition } from '../records/client'
import type { Entrada, NotaAbierta, ReciboEntrada, Tipo } from './datos'

// Generador con semilla: las muestras salen idénticas en cada corrida (regresión visual).
function azar(semilla: number) {
  let s = semilla
  return () => ((s = (s * 1103515245 + 12345) % 2 ** 31) / 2 ** 31)
}

const FRASES = [
  'Refiere dormir mejor desde la última sesión.',
  'Describe tensión en el trabajo y discusiones frecuentes en casa.',
  'Se trabaja en identificar pensamientos automáticos ante la crítica.',
  'Practica respiración diafragmática dos veces al día.',
  'Reporta menos episodios de preocupación por la tarde.',
  'Se acuerda revisar el registro de actividades la próxima semana.',
  'Expresa interés en retomar el ejercicio y ver a sus amistades.',
  'Sin ideación suicida; niega consumo de sustancias.',
]

const SOAP: TemplateDefinition = {
  clave: 'soap',
  nombre: { es: 'SOAP', en: 'SOAP' },
  campos: [
    { id: 'subjetivo', tipo: 'texto_enriquecido', etiqueta: { es: 'Subjetivo', en: 'Subjective' } },
    { id: 'objetivo', tipo: 'texto_enriquecido', etiqueta: { es: 'Objetivo', en: 'Objective' } },
    { id: 'analisis', tipo: 'texto_enriquecido', etiqueta: { es: 'Análisis', en: 'Assessment' } },
    { id: 'plan', tipo: 'texto_enriquecido', etiqueta: { es: 'Plan', en: 'Plan' } },
    { id: 'animo', tipo: 'escala', etiqueta: { es: 'Estado de ánimo', en: 'Mood' }, min: 0, max: 10 },
    { id: 'riesgo_suicida', tipo: 'si_no', etiqueta: { es: 'Riesgo suicida', en: 'Suicide risk' } },
  ],
}

function texto(r: () => number, parrafos: number): string {
  return Array.from({ length: parrafos }, () =>
    Array.from({ length: 1 + Math.floor(r() * 6) }, () => FRASES[Math.floor(r() * FRASES.length)]).join(' '),
  ).join('\n\n')
}

function nota(r: () => number, i: number): NotaAbierta {
  const fecha = new Date(Date.UTC(2026, 0, 7 + i * 7, 17, 0)).toISOString()
  const sha = Array.from({ length: 64 }, () => '0123456789abcdef'[Math.floor(r() * 16)]).join('')
  const conTabla = i % 4 === 2
  const plan = conTabla
    ? `### Registro de la semana\n\n| Día | Ánimo | Horas de sueño |\n|---|---|---|\n| Lunes | 5 | 6 |\n| Martes | 6 | 7 |\n| Miércoles | 6 | 7 |\n| Jueves | 7 | 8 |\n\n${texto(r, 1)}`
    : `- ${FRASES[i % FRASES.length]}\n- ${FRASES[(i + 3) % FRASES.length]}\n\n${texto(r, 1 + Math.floor(r() * 2))}`
  const out: NoteOut = {
    uid: `00000000-0000-4000-8000-${String(i).padStart(12, '0')}`,
    autor: 1,
    autor_nombre: 'Mariana Sintética López',
    autor_cedula: '1234567',
    plantilla: 1,
    version_plantilla: 1,
    rev: 1,
    sobre: '',
    con_alerta: false,
    firmada: true,
    fecha_firma: fecha,
    sha256: sha,
    firma_autor: null,
    autor_firma_publica: null,
    creada: fecha,
    actualizada: fecha,
    anexos: [],
    adjuntos: [],
  }
  return {
    nota: out,
    definicion: SOAP,
    firma: 'ok',
    contenido: {
      campos: {
        subjetivo: texto(r, 1 + Math.floor(r() * 4)),
        objetivo: texto(r, 1 + Math.floor(r() * 2)),
        analisis: texto(r, 1 + Math.floor(r() * 3)),
        plan,
        animo: 3 + (i % 6),
        riesgo_suicida: false,
      },
      alertas: [],
    },
    anexos: i % 5 === 1 ? [{ fecha: new Date(Date.UTC(2026, 0, 9 + i * 7, 16)).toISOString(), texto: 'Corrección: la sesión duró **50 minutos**, no 45.' }] : [],
  }
}

const PACIENTE: Patient = {
  id: 1,
  nombres: 'Lucía Fernanda',
  apellidos: 'Prueba Ejemplo',
  fecha_nacimiento: '1988-04-12',
  sexo: 'F',
  telefono: '55 1234 5678',
  email: 'lucia@ejemplo.invalid',
  domicilio: 'Calle Ficticia 123, Col. Inventada, Ciudad de México',
  pais: { curp: 'PUEL880412MDFRJC09' },
  alta: '2026-01-07',
  ultima_atencion: '2026-06-01',
  archivado: null,
}

export function muestra(tipo: Tipo): Entrada {
  const r = azar(7731)
  const notas = Array.from({ length: tipo === 'nota' ? 1 : 24 }, (_, i) => nota(r, tipo === 'nota' ? 2 : i))
  return {
    tipo,
    organizacion: 'Consultorio Sintético',
    yo: { nombre: 'Mariana Sintética López', cedula: '1234567' },
    pacientes: [PACIENTE],
    secciones: {
      historia: { texto: `## Motivo de consulta\n\n${texto(r, 2)}\n\n## Antecedentes\n\n${texto(r, 2)}` },
      diagnosticos: {
        diagnosticos: [
          { codigo: '6B00', descripcion: 'Trastorno de ansiedad generalizada' },
          { codigo: '7A00', descripcion: 'Trastorno de insomnio crónico' },
        ],
        texto: 'Diagnóstico de trabajo; se revisa en tres meses.',
      },
      medicacion: { texto: '- Sertralina 50 mg, una vez al día (indicada por psiquiatría)' },
      consentimientos: { aviso_version: '2026-01', firma: 'Lucía Fernanda Prueba Ejemplo', fecha: '2026-01-07T17:00:00Z' },
    },
    notas,
    ahora: '2026-06-02T18:30:00Z',
  }
}

const recibo = (r: Partial<ReciboEntrada['recibo']>): ReciboEntrada => ({
  organizacion: 'Consultorio Sintético',
  yo: { nombre: 'Mariana Sintética López', cedula: '1234567' },
  recibo: {
    numero: 1, monto: '300.00', moneda: 'MXN', tipo: 'anticipo', metodo: 'transferencia', fecha: '2026-11-26T18:00:00Z', anulado: false,
    paciente: 'Ana Prueba López', concepto: 'Sesión', cita: '2026-11-27T16:00:00Z', ...r,
  },
  ahora: '2026-11-26T18:00:00Z',
})

/** Recibos que también arma Monali Lite: los dos tipos, los cuatro métodos, uno anulado, y horas de madrugada, mediodía y noche. */
export const RECIBOS: { nombre: string; idioma: 'es-MX' | 'en'; entrada: ReciboEntrada }[] = [
  { nombre: 'recibo', idioma: 'es-MX', entrada: recibo({}) },
  {
    nombre: 'recibo-anulado',
    idioma: 'es-MX',
    entrada: recibo({ numero: 1204, monto: '99999999.99', tipo: 'pago', metodo: 'efectivo', anulado: true, fecha: '2026-03-01T06:05:00Z', cita: '2026-03-02T05:59:00Z' }),
  },
  { nombre: 'recibo-tarjeta', idioma: 'es-MX', entrada: recibo({ numero: 2, monto: '0.05', tipo: 'pago', metodo: 'tarjeta', cita: '2026-05-05T22:30:00Z' }) },
  { nombre: 'recibo-en', idioma: 'en', entrada: recibo({ numero: 3, monto: '1250.50', metodo: 'otro', anulado: true, cita: '2026-08-09T01:07:00Z' }) },
]
