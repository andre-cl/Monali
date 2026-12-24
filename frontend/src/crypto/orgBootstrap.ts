/**
 * E2E: la primera llave de organización la crea el navegador del administrador en su primer
 * inicio de sesión. El servidor solo recibe las entregas selladas y firmadas.
 */
import sodium from 'libsodium-wrappers-sumo'

import { api } from '../api/client'
import { seal } from './envelope'
import { b64e, randomKey } from './keys'
import { grantMessage, sign } from './signing'
import { TrustError } from './trust'

/** Lo que usa de GET /api/crypto/org. */
interface OrgState {
  organizacion: number
  miembros: { usuario: number; publica: string }[]
}

/** Llave nueva y el cuerpo para POST /api/crypto/org/rotar (sin expedientes: aún no hay).
 *
 * Solo para mí y con mi pública calculada aquí: recién creada la organización no hay nadie más.
 * Si el servidor lista a otra persona pudieron meterla directo en la base, y sellarle la llave
 * le daría todo lo que se escriba después; mejor no sellar y avisar (TrustError 'destinatarios').
 */
export function firstOrgKey(state: OrgState, privateKey: Uint8Array, userId: number) {
  if (state.miembros.some(({ usuario }) => usuario !== userId)) throw new TrustError('destinatarios')
  const key = randomKey()
  const keyId = `org:${state.organizacion}:${sodium.to_hex(sodium.randombytes_buf(6))}`
  const sealed = seal(sodium.crypto_scalarmult_base(privateKey), keyId, key)
  const body = {
    key_id: keyId,
    entregas: { [userId]: b64e(sealed) },
    firmas: { [userId]: b64e(sign(privateKey, grantMessage(keyId, userId, sealed))) },
    expedientes: {},
  }
  return { key, body }
}

export async function createFirstOrgKey(privateKey: Uint8Array, userId: number): Promise<void> {
  const state = await api<OrgState>('/api/crypto/org')
  const { key, body } = firstOrgKey(state, privateKey, userId)
  sodium.memzero(key) // la recibimos de vuelta en nuestra entrega, como cualquier miembro
  await api('/api/crypto/org/rotar', { method: 'POST', body })
}
