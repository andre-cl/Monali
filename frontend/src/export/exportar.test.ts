// @vitest-environment node
import { beforeAll, describe, expect, it } from 'vitest'

import { ready } from '../crypto/envelope'
import { b64e, randomKey } from '../crypto/keys'
import i18n from '../i18n'
import type { Patient } from '../patients/types'
import { encryptNote, encryptSection, recordKeyId, type NoteOut, type TemplateDefinition } from '../records/client'
import { abierta, paquete, type Expediente, type Reunido } from './exportar'
import { leerZip } from './leerZip'
import { abrirPaquete } from './paquete'

const CANARIO = 'CANARIO-7731'
const UID = '3f1c2a4e-0000-4000-8000-000000000001'
const NOTA = '3f1c2a4e-0000-4000-8000-000000000002'
const DEF = {
  nombre: { es: 'SOAP', en: 'SOAP' },
  campos: [{ id: 'subjetivo', tipo: 'texto_enriquecido', etiqueta: { es: 'Subjetivo', en: 'Subjective' } }],
} as unknown as TemplateDefinition
const quien = { organizacion: 'Consultorio Sintético', nombre: 'Mariana Sintética' }
const dec = new TextDecoder()
let r: Reunido
let key: Uint8Array

beforeAll(async () => {
  await ready
  await i18n.changeLanguage('es-MX')
  key = randomKey()
  const kid = recordKeyId(UID, 1)
  const nota = encryptNote(key, kid, UID, NOTA, 1, DEF, { subjetivo: `Duerme **poco** ${CANARIO}` }, { templateId: 7, templateVersion: 1, complete: true })
  const noteOut = {
    uid: NOTA, autor: 1, autor_nombre: 'Mariana Sintética', autor_cedula: '', plantilla: 7, version_plantilla: 1,
    rev: 1, sobre: nota.sobre, con_alerta: false, firmada: true, fecha_firma: '2026-11-20T18:00:00Z', sha256: 'ab'.repeat(32),
    firma_autor: null, autor_firma_publica: null, creada: '2026-11-20T17:00:00Z', actualizada: '', anexos: [], adjuntos: [],
  } satisfies NoteOut
  const exp: Expediente = {
    uid: UID, responsable: 1, pacientes: [1], version_llave: 1, rotacion_pendiente: false, creado: '', acceso: null, llaves: [],
    secciones: { historia: { autor: 1, fecha: '', ...encryptSection(key, kid, UID, 'historia', 1, { motivo: CANARIO }) } },
    adjuntos: [], historial: [], notas: [noteOut], pruebas: [], consentimientos: [], tareas: [],
  }
  const paciente = { id: 1, nombres: '=HYPERLINK("x")', apellidos: 'Prueba', alta: '2026-11-01', ultima_atencion: null, archivado: null } as Patient
  r = {
    uid: 'exp-1',
    capaA: { pacientes: [paciente], tipos: [], citas: [{ uid: 'c1', inicio: 'a', fin: 'b', paciente: 1, terapeuta: 1, tipo: 1, estado: 'completada' }], pagos: [], gastos: [] },
    expedientes: [{ exp, keys: new Map([[kid, key]]) }],
    sinLlave: 0,
    adjuntos: new Map(),
    plantillas: new Map([['7-1', DEF]]),
  }
})

describe('exportar', () => {
  it('el paquete lleva los sobres tal cual y las llaves para la importación', async () => {
    const blob = paquete(r, quien, 'una frase larga para el paquete 2026', { ops: 1, mem: 8192 })
    const { manifest, entradas } = abrirPaquete(new Uint8Array(await blob.arrayBuffer()), 'una frase larga para el paquete 2026')
    expect([...entradas.keys()]).toEqual(['capa-a.json', `expedientes/${UID}.json`, 'plantillas/7-1.json'])
    const exp = JSON.parse(dec.decode(entradas.get(`expedientes/${UID}.json`)))
    expect(exp.notas[0].sobre).toBe(r.expedientes[0].exp.notas[0].sobre)
    expect(exp.llaves_abiertas).toEqual({ [recordKeyId(UID, 1)]: b64e(key) })
    expect(manifest.exportacion).toBe('exp-1')
    expect(manifest.conteos).toMatchObject({ pacientes: 1, expedientes: 1, notas: 1, citas: 1 })
  })

  it('la copia abierta trae JSON, CSV, Markdown por nota y PDF por expediente', async () => {
    const pdf = async () => new Blob(['%PDF-falso'])
    const archivos = await leerZip(await abierta(r, quien, pdf))
    expect([...archivos.keys()]).toEqual(['datos.json', 'pacientes.csv', 'citas.csv', `notas/${UID}/2026-11-20-${NOTA}.md`, `pdf/${UID}.pdf`])
    const datos = JSON.parse(dec.decode(archivos.get('datos.json')))
    expect(datos.expedientes[0].secciones.historia.motivo).toBe(CANARIO)
    expect(datos.expedientes[0].notas[0].contenido.campos.subjetivo).toContain(CANARIO)
    const md = dec.decode(archivos.get(`notas/${UID}/2026-11-20-${NOTA}.md`))
    expect(md).toMatch(/^# SOAP/)
    expect(md).toContain('## Subjetivo\n\nDuerme **poco**')
    const csv = dec.decode(archivos.get('pacientes.csv'))
    expect(csv.split('\r\n')[0]).toContain('Nombres')
    expect(csv).toContain(`"'=HYPERLINK(""x"")"`) // una fórmula no se ejecuta al abrir en una hoja de cálculo
    expect(dec.decode(archivos.get(`pdf/${UID}.pdf`))).toBe('%PDF-falso')
  })
})
