// @vitest-environment node
/**
 * Monali y Monali Lite se leen uno al otro. Cada uno deja en lite/nucleo/tests/muestras un paquete
 * sintético que el otro abre en sus pruebas, sin necesitar sus herramientas: `make lite-muestras`
 * los vuelve a escribir (el de aquí, con MONALI_MUESTRA_LITE=1).
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import sodium from 'libsodium-wrappers-sumo'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { ready } from '../crypto/envelope'
import { b64d, b64e, newKeypair, randomKey } from '../crypto/keys'
import { attachmentMessage, fingerprint, noteMessage, sign, signPublic, verify } from '../crypto/signing'
import type { Patient } from '../patients/types'
import {
  checkNote,
  consentHash,
  decryptAddendum,
  decryptAttachment,
  decryptAttachmentMeta,
  decryptConsent,
  decryptNote,
  decryptResult,
  decryptSection,
  decryptTask,
  encryptAddendum,
  encryptAttachment,
  encryptConsent,
  encryptNote,
  encryptResult,
  encryptSection,
  encryptTask,
  fillConsent,
  noteParent,
  noteSignatureStatus,
  parentOf,
  recordKeyId,
  remoteKeyId,
  remoteKeypair,
  sealRemoteConsent,
  sealRemoteResult,
  signNote,
  type AttachmentOut,
  type NoteOut,
  type TemplateDefinition,
} from '../records/client'
import { keyOf } from '../records/useRecord'
import { paquete, type Expediente, type Reunido } from './exportar'
import { adjuntosDe, leer } from './importar'

vi.mock('../api/client', () => ({ api: vi.fn(), ApiError: class extends Error {}, csrfToken: vi.fn() }))

const MUESTRAS = join(dirname(fileURLToPath(import.meta.url)), '../../../lite/nucleo/tests/muestras')
const FRASE = 'muestra sintética sin datos reales'
const FECHA = '2026-11-20T18:00:00Z'
const uid = (n: number) => `3f1c2a4e-0000-4000-8000-${String(n).padStart(12, '0')}`
const enc = new TextEncoder()
const PDF = enc.encode('%PDF-1.4 sintético')

const PLANTILLA = {
  clave: 'sesion',
  nombre: { es: 'Sesión', en: 'Session' },
  descripcion: { es: 'Sintética', en: 'Synthetic' },
  campos: [
    { id: 'motivo', tipo: 'texto_enriquecido', etiqueta: { es: 'Motivo', en: 'Reason' }, obligatorio: true },
    { id: 'horas', tipo: 'numero', etiqueta: 'Horas', ayuda: 'De sueño', alerta: { a_lo_mas: 4.5 } },
  ],
} as TemplateDefinition

/** Un expediente con todo lo que Monali exporta, y otro cuya llave no se pudo abrir. */
function reunido(): Reunido {
  const yo = newKeypair()
  const publica = b64e(signPublic(yo.privateKey))
  const EXP = uid(1)
  const [v1, v2] = [randomKey(), randomKey()]
  const [id1, id2] = [recordKeyId(EXP, 1), recordKeyId(EXP, 2)]
  const adjuntos = new Map<string, Uint8Array>()

  const adjunto = (contenido: Uint8Array, nota: string | null, anexo: string | null): AttachmentOut => {
    const parte = encryptAttachment(v2, id2, EXP, 'estudio sintético.pdf', contenido, nota && noteParent(nota, anexo))
    adjuntos.set(parte.uid, parte.archivo)
    const mensaje = attachmentMessage(EXP, nota, anexo, parte.uid, b64d(parte.meta), parte.archivo)
    return {
      uid: parte.uid, meta: parte.meta, tamano: parte.archivo.length, fecha: FECHA, nota, anexo, archivado: null,
      autor: 1, firma: b64e(sign(yo.privateKey, mensaje)), autor_firma_publica: publica,
    }
  }
  const grande = new Uint8Array(70_000) // más de un trozo de 64 KiB
  grande.set(PDF)
  const suelto = adjunto(grande, null, null)
  const deNota = adjunto(PDF, uid(11), null)
  const anexo = encryptAddendum(v2, id2, EXP, uid(11), 'Aclaración sintética')
  const deAnexo = adjunto(PDF, uid(11), anexo.uid)

  const nota = (n: number, llave: Uint8Array, id: string, valores: Record<string, unknown>, extra: Partial<NoteOut>): NoteOut => {
    const s = encryptNote(llave, id, EXP, uid(n), 2, PLANTILLA, valores, { templateId: 7, templateVersion: 1, complete: true })
    return {
      uid: uid(n), autor: 1, autor_nombre: 'Mariana Sintética', autor_cedula: '1234567', ...s, firmada: false, fecha_firma: null,
      sha256: null, firma_autor: null, autor_firma_publica: publica, creada: FECHA, actualizada: FECHA, anexos: [], adjuntos: [], ...extra,
    }
  }
  const firmada = (n: NoteOut, firma: string): NoteOut => ({
    ...n, firmada: true, fecha_firma: FECHA, firma_autor: firma, sha256: sodium.to_hex(sodium.crypto_hash_sha256(b64d(n.sobre))),
  })
  const conAdjunto = nota(11, v2, id2, { motivo: 'Durmió **mejor**', horas: 4.5 }, {
    adjuntos: [deNota],
    anexos: [{ ...anexo, autor: 1, fecha: FECHA, adjuntos: [deAnexo] }],
  })
  const vieja = nota(12, v1, id1, { motivo: 'Nota de antes' }, {})
  const firmaVieja = b64e(sign(yo.privateKey, noteMessage(EXP, vieja.uid, vieja.rev, b64d(vieja.sobre))))

  const resultado = { respuestas: { r1: 2, r2: 1 }, puntajes: { total: { puntaje: 3, corte: 0 } }, alertas: ['r2'] }
  const prueba = (n: number, origen: string, sobre: string) => ({
    uid: uid(n), prueba: 9, clave: 'phq9', version_prueba: 1, sobre, con_alerta: true, origen, autor: 1, fecha: FECHA, adjunto: null, cita: uid(50),
  })
  const texto = fillConsent('Yo, {{paciente}}, acepto.', { paciente: 'Ana Prueba' })
  const aceptado = { texto, nombre: 'Ana Prueba', trazo: null }
  const consentimiento = (n: number, metodo: string, sobre: string) => ({
    uid: uid(n), tipo: 'tratamiento', metodo, plantilla_version: 12, texto_sha256: consentHash(texto), sobre, adjunto: null,
    autor: 1, firmado: FECHA, revocado: null, ip: null, user_agent: '',
  })
  const link = remoteKeypair(v2, uid(60)).publicKey
  const idRemoto = remoteKeyId(id2, uid(60))

  const base = { responsable: 1, responsable_nombre: 'Mariana Sintética', rotacion_pendiente: false, creado: FECHA, acceso: [1], llaves: [] }
  const seccion = (llave: Uint8Array, id: string, version: number) => ({
    ...encryptSection(llave, id, EXP, 'historia', version, { motivo: `Versión ${version}` }), autor: 1, fecha: FECHA,
  })
  const [s1, s2] = [seccion(v1, id1, 1), seccion(v2, id2, 2)]
  const completo: Expediente = {
    ...base, uid: EXP, pacientes: [1], version_llave: 2,
    secciones: { historia: s2 },
    historial: [{ seccion: 'historia', ...s1 }, { seccion: 'historia', ...s2 }],
    adjuntos: [suelto, deNota, deAnexo],
    notas: [
      firmada(conAdjunto, signNote(yo.privateKey, EXP, conAdjunto.uid, conAdjunto.rev, conAdjunto.sobre, conAdjunto.adjuntos)),
      firmada(vieja, firmaVieja),
      nota(13, v2, id2, { motivo: 'Borrador' }, {}),
    ],
    pruebas: [
      prueba(21, 'sesion', encryptResult(v2, id2, EXP, uid(21), resultado, { testId: 9, testVersion: 1 }).sobre),
      prueba(22, 'remota', sealRemoteResult(link, idRemoto, EXP, uid(22), resultado).sobre),
    ],
    consentimientos: [
      consentimiento(31, 'sesion', encryptConsent(v2, id2, EXP, uid(31), aceptado).sobre),
      consentimiento(32, 'link', sealRemoteConsent(link, idRemoto, EXP, uid(32), aceptado).sobre),
    ],
    tareas: [{
      ...encryptTask(v2, id2, EXP, uid(41), 1, 'Registro de sueño'), uid: uid(41), autor: 1, paciente: 1, fecha_limite: '2026-12-01',
      estado: 'pendiente', enviar_al_paciente: false, actualizada: FECHA,
    }],
  }
  const cerrado: Expediente = {
    ...base, uid: uid(2), pacientes: [1], version_llave: 1, secciones: {}, historial: [], adjuntos: [], notas: [], pruebas: [], consentimientos: [], tareas: [],
  }
  const paciente: Patient = {
    id: 1, nombres: 'Ana', apellidos: 'Prueba', telefono: '55 0000 0001', pais: { curp: '' }, avisos_off: [],
    alta: FECHA, ultima_atencion: null, archivado: null, ejemplo: true,
  }
  const cita = {
    uid: uid(50), terapeuta: 1, paciente: 1, paciente_nombre: 'Ana Prueba', liga: '', tipo: 3, sala: 4, inicio: FECHA,
    fin: '2026-11-20T18:50:00Z', estado: 'completada', serie: null, confirmo_asistencia: null, precio: '800.00',
  }
  const capaA = {
    pacientes: [paciente],
    tipos: [{ id: 3, nombre: 'Sesión', duracion: 50, precio: '800.00', moneda: 'MXN', color: '#336699', modalidad: 'presencial', activo: true, prueba: null, reservable: false }],
    citas: [cita],
    pagos: [{ uid: uid(51), numero: 1, monto: '800.00', tipo: 'pago', metodo: 'efectivo', pagado: FECHA, anulado: false, cita: uid(50), anulado_el: null }],
    gastos: [{ uid: uid(52), concepto: 'Renta sintética', categoria: 'renta', monto: '1200.50', fecha: '2026-11-01', terapeuta: null, sala: 4, mensual: true, hasta: null }],
    salas: [{ id: 4, nombre: 'Sala 1', consultorio: 'Centro', direccion: '' }],
    personas: [{ id: 1, nombre: 'Mariana Sintética', cedula: '1234567', firma_publica: publica }],
    plantillas: [{ id: 11, plantilla: 7, clave: 'sesion', tipo: 'nota', version: 1, propia: true, fuente: 'clave: sesion' }],
    yo: 1,
  }
  return {
    uid: uid(99), capaA, sinLlave: 1, adjuntos, plantillas: new Map([['7-1', PLANTILLA]]),
    expedientes: [{ exp: completo, keys: new Map([[id1, v1], [id2, v2]]) }, { exp: cerrado, keys: new Map() }],
  }
}

/** Abre con el código de Monali todo lo que trae un paquete y comprueba sus firmas. */
function revisar(bytes: Uint8Array) {
  const { manifest, capaA, expedientes, adjuntos } = leer(bytes, FRASE)
  const personas = capaA.personas as { id: number; firma_publica: string }[]
  const publicas = new Map(personas.map((p) => [p.id, b64d(p.firma_publica)]))
  const abiertos = expedientes.map((exp) => {
    const llaves = new Map(Object.entries(exp.llaves_abiertas).map(([id, k]) => [id, b64d(k)]))
    const de = (sobre: string) => keyOf(llaves, sobre)!
    return {
      secciones: exp.historial.map((s) => decryptSection(de(s.sobre), exp.uid, s.seccion, s.version, s.sobre)),
      notas: exp.notas.map((n) => ({
        firma: noteSignatureStatus(n, exp.uid),
        contenido: decryptNote(de(n.sobre), exp.uid, n.uid, n.rev, n.sobre),
        anexos: n.anexos.map((x) => decryptAddendum(de(x.sobre), exp.uid, n.uid, x.uid, x.sobre)),
      })),
      adjuntos: adjuntosDe(exp).map((a) => {
        const datos = adjuntos.get(a.uid)!
        const mensaje = attachmentMessage(exp.uid, a.nota, a.anexo, a.uid, b64d(a.meta), datos)
        expect(a.tamano).toBe(datos.length)
        return {
          firma: verify(publicas.get(a.autor)!, mensaje, b64d(a.firma!)),
          meta: decryptAttachmentMeta(de(a.meta), exp.uid, a.uid, a.meta, parentOf(a)),
          bytes: decryptAttachment(de(a.meta), exp.uid, a.uid, datos, parentOf(a)),
        }
      }),
      tareas: exp.tareas.map((t) => decryptTask(de(t.sobre), exp.uid, t.uid, t.rev, t.sobre)),
      exp,
      de,
    }
  })
  return { manifest, capaA, publicas, abiertos }
}

/** Una sola nota, firmada, con un anexo y adjuntos en cada lugar: la firma la privada que Lite usa en su prueba. */
function unaNota(): Reunido {
  const privada = new Uint8Array(32).fill(5)
  const publica = b64e(signPublic(privada))
  const [EXP, NOTA] = [uid(3), uid(14)]
  const [llave, id] = [randomKey(), recordKeyId(EXP, 1)]
  const valores = { motivo: 'Durmió **mejor**', horas: 4.5 }
  const s = encryptNote(llave, id, EXP, NOTA, 2, PLANTILLA, valores, { templateId: 7, templateVersion: 1, complete: true })
  const adjuntos = new Map<string, Uint8Array>()
  const adjunto = (nombre: string, nota: string | null, anexo: string | null, archivado: string | null = null): AttachmentOut => {
    const parte = encryptAttachment(llave, id, EXP, nombre, enc.encode(`%PDF-1.7 ${nombre}`), nota && noteParent(nota, anexo))
    adjuntos.set(parte.uid, parte.archivo)
    const mensaje = attachmentMessage(EXP, nota, anexo, parte.uid, b64d(parte.meta), parte.archivo)
    return {
      uid: parte.uid, meta: parte.meta, tamano: parte.archivo.length, fecha: FECHA, nota, anexo, archivado,
      autor: 1, firma: b64e(sign(privada, mensaje)), autor_firma_publica: publica,
    }
  }
  const anexo = encryptAddendum(llave, id, EXP, NOTA, 'Aclaración sintética')
  const suyos = [adjunto('estudio sintético.pdf', NOTA, null), adjunto('dibujo sintético.pdf', NOTA, null, FECHA)]
  const delAnexo = adjunto('carta sintética.pdf', NOTA, anexo.uid)
  const todos = [adjunto('suelto sintético.pdf', null, null), ...suyos, delAnexo]
  const nota: NoteOut = {
    uid: NOTA, autor: 1, autor_nombre: 'Mariana Sintética', autor_cedula: '', ...s, firmada: true, fecha_firma: FECHA,
    sha256: sodium.to_hex(sodium.crypto_hash_sha256(b64d(s.sobre))), firma_autor: signNote(privada, EXP, NOTA, 2, s.sobre, suyos),
    autor_firma_publica: publica, creada: FECHA, actualizada: FECHA, adjuntos: suyos,
    anexos: [{ ...anexo, autor: 1, fecha: FECHA, adjuntos: [delAnexo] }],
  }
  const exp: Expediente = {
    uid: EXP, pacientes: [1], version_llave: 1, secciones: {}, historial: [], adjuntos: todos, notas: [nota], pruebas: [], consentimientos: [], tareas: [],
    responsable: 1, rotacion_pendiente: false, creado: FECHA, acceso: [1], llaves: [],
  }
  const capaA = {
    pacientes: [], tipos: [], citas: [], pagos: [], gastos: [], salas: [], plantillas: [], yo: 1,
    personas: [{ id: 1, nombre: 'Mariana Sintética', cedula: '', firma_publica: publica }],
  }
  return { uid: uid(98), capaA, sinLlave: 0, adjuntos, plantillas: new Map(), expedientes: [{ exp, keys: new Map([[id, llave]]) }] }
}

beforeAll(() => ready)

describe('paquetes entre Monali y Monali Lite', () => {
  it('el de Monali abre aquí antes de dárselo a Lite', async () => {
    const quien = { organizacion: 'Consultorio Sintético', nombre: 'Mariana Sintética' }
    const blob = paquete(reunido(), quien, FRASE, { ops: 1, mem: 8192 })
    const bytes = new Uint8Array(await blob.arrayBuffer())
    const { abiertos } = revisar(bytes)
    expect(abiertos[0].notas.map((n) => n.firma)).toEqual(['ok', 'ok', 'sin'])
    expect(abiertos[0].adjuntos.map((a) => a.firma)).toEqual([true, true, true])
    if (process.env.MONALI_MUESTRA_LITE) writeFileSync(join(MUESTRAS, 'de-monali.monali'), bytes)
  })

  it('una nota que firma Monali, para que Lite la verifique', async () => {
    const quien = { organizacion: 'Consultorio Sintético', nombre: 'Mariana Sintética' }
    const bytes = new Uint8Array(await paquete(unaNota(), quien, FRASE, { ops: 1, mem: 8192 }).arrayBuffer())
    const [{ notas, adjuntos }] = revisar(bytes).abiertos
    expect(adjuntos.map((a) => a.firma)).toEqual([true, true, true, true])
    expect(notas).toEqual([{ firma: 'ok', contenido: { campos: { motivo: 'Durmió **mejor**', horas: 4.5 }, alertas: ['horas'] }, anexos: ['Aclaración sintética'] }])
    if (process.env.MONALI_MUESTRA_LITE) writeFileSync(join(MUESTRAS, 'nota-de-monali.monali'), bytes)
  })

  it('una nota firmada al usar Lite verifica en Monali, con su plantilla, sus alertas y su anexo', () => {
    const { capaA, abiertos } = revisar(new Uint8Array(readFileSync(join(MUESTRAS, 'nota-de-lite.monali'))))
    const [{ exp, notas, adjuntos }] = abiertos
    const campos = {
      relato: 'Voló sobre un **archipiélago**', titulo: 'Vuelo', animo: 2, riesgo: true, clima: 'crisis', cuando: '2026-02-28', horas: 4.5,
    }
    const alertas = ['animo', 'riesgo', 'clima', 'horas']
    expect(notas).toEqual([{ firma: 'ok', contenido: { campos, alertas }, anexos: ['Olvidó mencionar el crepúsculo'] }])
    const { fuente } = (capaA.plantillas as { fuente: string }[])[0]
    expect(checkNote(JSON.parse(fuente) as TemplateDefinition, campos, true)).toEqual(alertas)
    // Los adjuntos verifican uno por uno, y la firma de la nota cubre los suyos.
    const texto = (b: Uint8Array) => new TextDecoder().decode(b)
    expect(adjuntos.map((a) => [a.firma, a.meta.nombre, a.meta.tipo, texto(a.bytes)])).toEqual([
      ['Electroencefalograma.pdf', 'Ondas parsimoniosas'],
      ['Radiografía.pdf', 'Escoliosis leve'],
      ['Polisomnografía.pdf', 'Apnea intermitente'],
      ['Autorretrato.pdf', 'Lápiz sobre papel de estraza'],
      ['Carta escolar.pdf', 'Ausencias frecuentes'],
    ].map(([nombre, dice]) => [true, nombre, 'application/pdf', `%PDF-1.7 ${dice}`]))
    // En otro expediente, con otra revisión o con otro sobre, la misma firma no vale.
    const [nota] = exp.notas
    expect(noteSignatureStatus(nota, uid(77))).toBe('mala')
    expect(noteSignatureStatus({ ...nota, rev: nota.rev + 1 }, exp.uid)).toBe('mala')
    expect(noteSignatureStatus({ ...nota, sobre: nota.anexos[0].sobre }, exp.uid)).toBe('mala')
    // Reordenar sus adjuntos no la cambia; quitar, agregar o cambiar uno, sí.
    const [uno, dos] = nota.adjuntos
    const con = (lista: AttachmentOut[]) => noteSignatureStatus({ ...nota, adjuntos: lista }, exp.uid)
    expect(nota.adjuntos).toHaveLength(2)
    expect(con([dos, uno])).toBe('ok')
    for (const lista of [[], [uno], [uno, dos, nota.anexos[0].adjuntos[0]], [uno, { ...dos, firma: uno.firma }]]) {
      expect(con(lista)).toBe('mala')
    }
  })

  it('Monali abre el que escribió Lite: sobres, firmas y plantilla', () => {
    const { manifest, capaA, publicas, abiertos } = revisar(new Uint8Array(readFileSync(join(MUESTRAS, 'de-lite.monali'))))
    expect(manifest.conteos).toEqual({
      pacientes: 1, citas: 1, pagos: 1, gastos: 1, expedientes: 1, notas: 2, anexos: 1, adjuntos: 3, pruebas: 1, consentimientos: 1, tareas: 1,
    })
    expect(capaA.pacientes[0]).toMatchObject({ nombres: 'Ana', apellidos: 'Prueba', telefono: '55 0000 0001' })
    expect(fingerprint(publicas.get(1)!)).toMatch(/^([0-9a-f]{4} ){7}[0-9a-f]{4}$/)
    expect(abiertos).toHaveLength(1)
    const [{ secciones, notas, adjuntos, tareas, exp, de }] = abiertos
    expect(secciones).toEqual([{ motivo: 'Versión 1' }])
    expect(notas).toEqual([
      { firma: 'ok', contenido: { campos: { motivo: 'Durmió **mejor**', horas: 4.5 }, alertas: ['horas'] }, anexos: ['Aclaración sintética'] },
      { firma: 'sin', contenido: { campos: { motivo: 'Borrador' }, alertas: [] }, anexos: [] },
    ])
    expect(checkNote(PLANTILLA, notas[0].contenido.campos, true)).toEqual(notas[0].contenido.alertas)
    expect(adjuntos.map((a) => [a.firma, a.meta.nombre, a.bytes.length])).toEqual([
      [true, 'estudio sintético.pdf', 70_000],
      [true, 'estudio sintético.pdf', PDF.length],
      [true, 'estudio sintético.pdf', PDF.length],
    ])
    expect(adjuntos[1].bytes).toEqual(PDF)
    expect(tareas).toEqual(['Registro de sueño'])
    const [r, c] = [exp.pruebas[0], exp.consentimientos[0]]
    expect(decryptResult(de(r.sobre), exp.uid, r.uid, r.sobre).puntajes.total.puntaje).toBe(3)
    const aceptado = decryptConsent(de(c.sobre), exp.uid, c.uid, c.sobre)
    expect(aceptado).toEqual({ texto: 'Yo, Ana Prueba, acepto.', nombre: 'Ana Prueba', trazo: null })
    expect(consentHash(aceptado.texto!)).toBe(c.texto_sha256)
  })
})
