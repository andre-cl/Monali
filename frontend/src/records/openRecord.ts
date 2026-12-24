import { api } from '../api/client'
import { keyring } from '../crypto/keyring'
import { randomKey } from '../crypto/keys'
import { newRecord } from './client'

/**
 * Abre un expediente nuevo: la llave la genera este navegador, la
 * entrega propia va firmada y, si la clínica es dueña de los pacientes, va también
 * la copia cifrada con la llave de organización.
 */
export async function openRecord(patientIds: number[]): Promise<string> {
  const me = keyring.current()
  if (!me) throw new Error('llaves_cerradas')
  const org = await api<{ propiedad: 'clinic' | 'therapist' }>('/api/org')
  const orgKey = org.propiedad === 'clinic' ? keyring.orgKey() : null
  if (org.propiedad === 'clinic' && !orgKey) throw new Error('sin_llave_org')
  const body = newRecord(randomKey(), { [me.userId]: me.publicKey }, { signerPrivate: me.privateKey, orgKey })
  await api('/api/expedientes', { method: 'POST', body: { pacientes: patientIds, ...body } })
  return body.record_uid
}
