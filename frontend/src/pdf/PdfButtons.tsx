import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import type { RecordDetail } from '../records/useRecord'
import { Notice } from '../ui/forms'
import type { Tipo } from './datos'
import { usePdf } from './usePdf'

/** Botones de PDF; la primera vez tarda porque baja el compilador (~28 MB) de la propia app. */
export function PdfButtons({ detail, keys, tipos, nota }: { detail: RecordDetail; keys: Map<string, Uint8Array>; tipos: Tipo[]; nota?: string }) {
  const { t } = useTranslation()
  const pdf = usePdf(detail, keys)
  return (
    <div className="acciones-pdf">
      {tipos.map((tipo) => (
        <Button key={tipo} className="boton-secundario" isDisabled={pdf.busy} onPress={() => void pdf.run(tipo, nota)}>
          {t(`pdf.botones.${tipo}`)}
        </Button>
      ))}
      <Notice>{pdf.busy ? t('pdf.generando') : ''}</Notice>
    </div>
  )
}
