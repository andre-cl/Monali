// @vitest-environment node
import sodium from 'libsodium-wrappers-sumo'
import { beforeAll, describe, expect, it } from 'vitest'

import vectors from '../../../spec/record-client-vectors.json'
import { ready } from '../crypto/envelope'
import { b64d, b64e } from '../crypto/keys'
import {
  NoteError,
  checkNote,
  consentHash,
  decryptConsent,
  encryptConsent,
  fillConsent,
  decryptAddendum,
  decryptAttachment,
  decryptAttachmentMeta,
  decryptNote,
  decryptResult,
  decryptSection,
  decryptTask,
  encryptNote,
  encryptResult,
  missingFields,
  noteParent,
  parentOf,
  openRemoteConsent,
  openRemoteResult,
  remoteKeyId,
  remoteKeypair,
  sealRemoteConsent,
  sealRemoteResult,
  recordKeyId,
  type TemplateDefinition,
} from './client'

const key = () => sodium.from_hex(vectors.key)
const r = vectors.record_uid

beforeAll(async () => {
  await ready
})

describe('cliente clínico: abre lo que cifró Python (mismos contextos)', () => {
  it('key_id y secciones, notas, anexos, tareas y adjuntos', () => {
    expect(recordKeyId(r, 1)).toBe(vectors.key_id)
    const s = vectors.section
    expect(decryptSection(key(), r, s.section, s.version, s.sobre)).toEqual(s.data)
    const n = vectors.note
    expect(decryptNote(key(), r, n.note_uid, n.rev, n.sobre)).toEqual(n.data)
    const a = vectors.addendum
    expect(decryptAddendum(key(), r, a.note_uid, a.uid, a.sobre)).toBe(a.text)
    const t = vectors.task
    expect(decryptTask(key(), r, t.uid, t.rev, t.sobre)).toBe(t.text)
    const at = vectors.attachment
    expect(decryptAttachmentMeta(key(), r, at.uid, at.meta)).toEqual(at.meta_data)
    expect(decryptAttachment(key(), r, at.uid, b64d(at.content))).toEqual(b64d(at.content_plain))
    const res = vectors.result
    expect(decryptResult(key(), r, res.uid, res.sobre)).toEqual(res.data)
  })

  it('adjuntos de nota y de anexo: atados a su padre (fase 9a)', () => {
    const plain = b64d(vectors.attachment.content_plain)
    for (const na of [vectors.note_attachment, vectors.addendum_attachment]) {
      const parent = noteParent(na.note_uid, na.addendum_uid)
      expect(parent).toBe(na.parent)
      expect(parentOf({ nota: na.note_uid, anexo: na.addendum_uid })).toBe(parent)
      expect(decryptAttachment(key(), r, na.uid, b64d(na.content), parent)).toEqual(plain)
      expect(() => decryptAttachment(key(), r, na.uid, b64d(na.content))).toThrow()
      expect(() => decryptAttachment(key(), r, na.uid, b64d(na.content), noteParent('otra'))).toThrow()
    }
    expect(parentOf({ nota: null, anexo: null })).toBeNull()
  })

  it('consentimiento: mismo texto, mismo hash y abre lo que cifró Python (fase 9b)', () => {
    const c = vectors.consent
    expect(fillConsent(c.template, c.values)).toBe(c.text)
    expect(consentHash(c.text)).toBe(c.sha256)
    expect(decryptConsent(key(), r, c.uid, c.sobre)).toEqual(c.data)
    const body = encryptConsent(key(), vectors.key_id, r, 'a', c.data)
    expect(decryptConsent(key(), r, 'a', body.sobre)).toEqual(c.data)
    expect(() => decryptConsent(key(), r, 'b', body.sobre)).toThrow()
  })

  it('resultado de prueba: ida y vuelta, y el contexto lo ata a su uid', () => {
    const data = vectors.result.data
    const body = encryptResult(key(), vectors.key_id, r, 'a', data, { testId: 1, testVersion: 1 })
    expect(body.con_alerta).toBe(true)
    expect(decryptResult(key(), r, 'a', body.sobre)).toEqual(data)
    expect(() => decryptResult(key(), r, 'b', body.sobre)).toThrow()
  })

  it('resultado remoto: misma pública del link que Python y abre lo que selló Python', () => {
    const rr = vectors.remote_result
    const { publicKey } = remoteKeypair(key(), rr.link_uid)
    expect(b64e(publicKey)).toBe(rr.public)
    expect(remoteKeyId(vectors.key_id, rr.link_uid)).toBe(rr.key_id)
    expect(openRemoteResult(key(), r, rr.uid, rr.sobre)).toEqual(rr.data)
  })

  it('resultado remoto: ida y vuelta; ni otro uid ni otra llave lo abren', () => {
    const rr = vectors.remote_result
    const { publicKey } = remoteKeypair(key(), rr.link_uid)
    const body = sealRemoteResult(publicKey, rr.key_id, r, 'a', rr.data)
    expect(body).toMatchObject({ uid: 'a', con_alerta: true })
    expect(openRemoteResult(key(), r, 'a', body.sobre)).toEqual(rr.data)
    expect(() => openRemoteResult(key(), r, 'b', body.sobre)).toThrow()
    expect(() => openRemoteResult(new Uint8Array(32), r, 'a', body.sobre)).toThrow()
  })

  it('consentimiento por link: abre lo que selló Python y el hash es el del texto (fase 9c)', () => {
    const rc = vectors.remote_consent
    expect(openRemoteConsent(key(), r, rc.uid, rc.sobre)).toEqual(rc.data)
    const { publicKey } = remoteKeypair(key(), rc.link_uid)
    const body = sealRemoteConsent(publicKey, rc.key_id, r, 'a', rc.data)
    expect(body.texto_sha256).toBe(rc.texto_sha256)
    expect(openRemoteConsent(key(), r, 'a', body.sobre)).toEqual(rc.data)
    expect(() => openRemoteConsent(key(), r, 'b', body.sobre)).toThrow()
    expect(() => openRemoteResult(key(), r, 'a', body.sobre)).toThrow() // ni como resultado
  })
})

describe('checkNote: mismos resultados que Python', () => {
  const definition = vectors.check_note.definition as TemplateDefinition
  it.each(vectors.check_note.cases)('%#', (c) => {
    const run = () => checkNote(definition, c.values as Record<string, unknown>, c.complete)
    if ('error' in c && c.error) {
      expect(run).toThrow(NoteError)
      try {
        run()
      } catch (e) {
        expect((e as NoteError).field).toBe(c.error)
      }
    } else {
      expect(run()).toEqual(c.alerts)
    }
  })

  it('missingFields: todos los obligatorios vacíos de una vez, en el orden de la plantilla', () => {
    const def: TemplateDefinition = {
      clave: 'x',
      nombre: 'X',
      campos: [
        { id: 'a', tipo: 'texto_enriquecido', etiqueta: 'A', obligatorio: true },
        { id: 'b', tipo: 'texto_corto', etiqueta: 'B' },
        { id: 'c', tipo: 'si_no', etiqueta: 'C', obligatorio: true },
        { id: 'd', tipo: 'texto_corto', etiqueta: 'D', obligatorio: true },
      ],
    }
    expect(missingFields(def, { a: '  ', d: 'listo' })).toEqual(['a', 'c'])
    expect(missingFields(def, { a: 'x', c: false, d: 'y' })).toEqual([]) // «No» es una respuesta
  })

  it('cifrar y descifrar una nota propia (con_alerta solo sí/no; cuál, dentro del sobre)', () => {
    const body = encryptNote(key(), vectors.key_id, r, 'n', 1, definition, { motivo: 'x', riesgo: true }, {
      templateId: 1,
      templateVersion: 1,
      complete: true,
    })
    expect(body.con_alerta).toBe(true)
    expect(decryptNote(key(), r, 'n', 1, body.sobre)).toEqual({ campos: { motivo: 'x', riesgo: true }, alertas: ['riesgo'] })
  })
})
