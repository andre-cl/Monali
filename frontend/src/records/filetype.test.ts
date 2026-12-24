// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'

import vectors from '../../../spec/filetype-vectors.json'
import { FileTypeError, audioFile, check, decodes, forDownload } from './filetype'
import { stubDecoder } from './stubDecoder'

const fromHex = (hex: string) => new Uint8Array(hex.match(/../g)?.map((byte) => parseInt(byte, 16)) ?? [])

describe('tipo de adjunto por contenido (mismos vectores que Python)', () => {
  it.each(vectors)('$name', (v) => {
    const run = () => check(v.name, fromHex(v.head), v.audio)
    if (v.error === null) {
      expect(run()).toBe(v.mime)
    } else {
      expect(run).toThrow(FileTypeError)
      expect(() => run()).toThrow(v.error)
    }
  })
})

describe('al descargar se vuelve a revisar (lo pudo subir otro cliente)', () => {
  const pdf = new TextEncoder().encode('%PDF-1.7 ...')
  const html = new TextEncoder().encode('<html><script>alert(1)</script>')

  it('el tipo y la extensión salen del contenido, no de lo que dice la metadata', () => {
    expect(forDownload('estudio.pdf', pdf)).toEqual({ name: 'estudio.pdf', type: 'application/pdf' })
    expect(forDownload('estudio.PDF', pdf)).toEqual({ name: 'estudio.PDF', type: 'application/pdf' })
    expect(forDownload('estudio.exe', pdf)).toEqual({ name: 'estudio.exe.pdf', type: 'application/pdf' })
  })

  it('el audio de una sesión guardado con su nota (fase 13f) también se descarga', () => {
    const webm = fromHex('1a45dfa39f428681')
    expect(forDownload('sesion.webm', webm)).toEqual({ name: 'sesion.webm', type: 'audio/webm' })
  })

  it('un contenido que no es PDF, JPEG ni PNG no se entrega', () => {
    expect(() => forDownload('estudio.pdf.html', html)).toThrow(FileTypeError)
  })
})

describe('audio que se puede guardar (fase 13f)', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('nombra el archivo por su contenido', async () => {
    stubDecoder(true)
    const m4a = new Blob([fromHex('0000001c667479704d344120') as BlobPart], { type: 'audio/mp4' })
    expect((await audioFile(m4a))?.name).toBe('sesion.m4a')
    const webm = new Blob([fromHex('1a45dfa39f428681') as BlobPart])
    expect((await audioFile(webm))?.name).toBe('sesion.webm')
  })

  it('lo que no reconoce no se guarda', async () => {
    expect(await audioFile(new Blob(['hola']))).toBeNull()
  })
  it('con firma de audio pero contenido que no decodifica no se guarda (fase 13h)', async () => {
    stubDecoder(false)
    expect(await audioFile(new Blob([fromHex('1a45dfa39f428681') as BlobPart]))).toBeNull()
  })

  it('sin decodificador en el navegador no se da por bueno', async () => {
    expect(await decodes(new Blob([fromHex('1a45dfa39f428681') as BlobPart]))).toBe(false)
  })
})
