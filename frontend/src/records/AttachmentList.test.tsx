import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { AttachmentList } from './AttachmentList'
import * as attachments from './attachments'
import type { AttachmentOut } from './client'

// El cifrado real se prueba en client.test.ts (entorno node); aquí solo la lista y sus botones.
vi.mock('./attachments', () => ({
  attachmentMeta: (_k: unknown, _r: unknown, a: AttachmentOut) =>
    a.uid.startsWith('audio')
      ? { nombre: `${a.uid}.webm`, tipo: 'audio/webm' }
      : { nombre: `${a.uid}.pdf`, tipo: 'application/pdf' },
  archiveAttachment: vi.fn(async () => ({})),
  downloadAttachment: vi.fn(async () => undefined),
  playAttachment: vi.fn(async () => 'blob:audio'),
  uploadAttachment: vi.fn(async () => 'nuevo'),
}))

const R = '00000000-0000-0000-0000-00000000000a'
const LATEST = { keyId: 'rec:a:1', key: new Uint8Array(32) }
const item = (uid: string, extra: Partial<AttachmentOut> = {}): AttachmentOut => ({
  uid,
  meta: '',
  tamano: 10,
  fecha: '2026-11-20T10:00:00Z',
  nota: null,
  anexo: null,
  archivado: null,
  autor: 1,
  firma: null,
  autor_firma_publica: null,
  ...extra,
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('Adjuntos (fase 9a)', () => {
  it('sube con su nota y archiva; lo archivado se ve pero ya no se archiva', async () => {
    const onChanged = vi.fn(async () => undefined)
    render(
      <AttachmentList
        uid={R}
        keys={new Map()}
        latest={LATEST}
        items={[item('vivo'), item('viejo', { archivado: '2026-11-21T10:00:00Z' })]}
        owner={{ nota: 'n1' }}
        canAdd
        canArchive={() => true}
        inputId="adjunto-nota"
        onChanged={onChanged}
      />,
    )
    expect(screen.getByText('vivo.pdf')).toBeTruthy()
    expect(screen.getByText(/archivado el/)).toBeTruthy()
    const archive = screen.getAllByRole('button', { name: 'Archivar' })
    expect(archive).toHaveLength(1) // solo el que no está archivado
    fireEvent.click(archive[0])
    await waitFor(() => expect(attachments.archiveAttachment).toHaveBeenCalledWith(R, 'vivo'))
    const file = new File(['%PDF-1.4'], 'a.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText(/Subir archivo/), { target: { files: [file] } })
    await waitFor(() => expect(attachments.uploadAttachment).toHaveBeenCalledWith(LATEST, R, file, { nota: 'n1' }))
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(2))
  })

  it('en una nota firmada solo se descarga', () => {
    render(
      <AttachmentList
        uid={R}
        keys={new Map()}
        latest={LATEST}
        items={[item('firmado', { nota: 'n1' })]}
        owner={{ nota: 'n1' }}
        canAdd={false}
        canArchive={() => false}
        inputId="adjunto-nota"
        onChanged={async () => undefined}
      />,
    )
    expect(screen.getByRole('button', { name: 'Descargar' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Archivar' })).toBeNull()
    expect(screen.queryByLabelText(/Subir archivo/)).toBeNull()
  })
})

describe('Reproductor de audio (fase 13g)', () => {
  it('solo el audio se escucha; baja al pulsar, no antes, y se revoca al salir', async () => {
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    const { container, unmount } = render(
      <AttachmentList
        uid={R}
        keys={new Map()}
        latest={LATEST}
        items={[item('audio1'), item('doc')]}
        canAdd={false}
        canArchive={() => false}
        inputId="adjunto"
        onChanged={async () => undefined}
      />,
    )
    const listen = screen.getAllByRole('button', { name: 'Escuchar' })
    expect(listen).toHaveLength(1) // el PDF no
    expect(attachments.playAttachment).not.toHaveBeenCalled()
    fireEvent.click(listen[0])
    await waitFor(() => expect(container.querySelector('audio')).not.toBeNull())
    expect(attachments.playAttachment).toHaveBeenCalledWith(expect.any(Map), R, expect.objectContaining({ uid: 'audio1' }))
    const audio = screen.getByLabelText('Audio de la sesión: audio1.webm')
    expect(audio.getAttribute('src')).toBe('blob:audio')
    expect(audio.hasAttribute('controls')).toBe(true)
    unmount()
    expect(revoke).toHaveBeenCalledWith('blob:audio')
    revoke.mockRestore()
  })
})
