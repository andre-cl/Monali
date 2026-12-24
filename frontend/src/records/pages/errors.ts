import type { TFunction } from 'i18next'

import { ApiError } from '../../api/client'
import { mensajeError } from '../../ui/avisos'

/** Mensaje claro para los 409 de escritura del expediente. */
export function writeError(e: unknown, t: TFunction): string {
  if (!(e instanceof ApiError)) return mensajeError(e, t)
  if (e.code === 'version') return t('expediente.conflicto')
  if (e.code === 'llave_vieja') return t('expediente.llaveVieja')
  if (e.code === 'rotacion_pendiente') return t('expediente.rotacion')
  return mensajeError(e, t)
}
