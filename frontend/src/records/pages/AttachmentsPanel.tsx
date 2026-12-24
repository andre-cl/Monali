import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { AttachmentList } from '../AttachmentList'
import type { RecordDetail } from '../useRecord'

/** Pestaña Adjuntos: todos los del expediente. Aquí se suben y archivan los sueltos; los de una nota,
 * desde la nota (fase 9a). */
export function AttachmentsPanel({ detail, keys, latest, canWrite }: { detail: RecordDetail; keys: Map<string, Uint8Array>; latest: { keyId: string; key: Uint8Array } | null; canWrite: boolean }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  return (
    <div className="panel">
      <AttachmentList
        uid={detail.uid}
        keys={keys}
        latest={latest}
        items={detail.adjuntos}
        canAdd={canWrite}
        canArchive={(a) => canWrite && !a.nota}
        inputId="adjunto"
        note={(a) => (a.anexo ? t('expediente.adjuntos.deAnexo') : a.nota ? t('expediente.adjuntos.deNota') : null)}
        onChanged={() => client.invalidateQueries({ queryKey: ['expediente', detail.uid] })}
      />
    </div>
  )
}
