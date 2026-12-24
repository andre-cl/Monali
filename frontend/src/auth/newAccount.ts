import { api } from '../api/client'
import { ready } from '../crypto/envelope'
import { fetchKeys } from '../app/session'
import { buildUserBundle, rewrapPrivateKey } from '../crypto/keys'
import { afterPaint } from '../ui/paint'

// El mismo piso que exige el servidor en sus ajustes: uno alterado no debe poder abaratar la
// contraseña de las cuentas nuevas.
const MIN_OPS = 2
const MIN_MEM = 64 * 1024 ** 2

/** Parámetros vigentes de Argon2id del servidor, nunca por debajo del piso. */
async function freshKdf() {
  const { ops, mem } = await api<{ ops: number; mem: number }>('/api/auth/kdf/nuevo')
  if (ops < MIN_OPS || mem < MIN_MEM) throw new Error('kdf')
  await afterPaint()
  await ready
  return { ops, mem }
}

/** Paquete de llaves para una cuenta nueva con los parámetros vigentes del servidor. */
export async function newBundle(password: string, keypair?: Parameters<typeof buildUserBundle>[3]) {
  const { ops, mem } = await freshKdf()
  return buildUserBundle(password, ops, mem, keypair)
}

/** Cambio de contraseña (ASVS B-01): lanza CryptoError si la actual no abre la privada. */
export async function changePassword(current: string, next: string) {
  const { ops, mem } = await freshKdf()
  const body = rewrapPrivateKey(current, next, await fetchKeys(), ops, mem)
  await api('/api/auth/contrasena', { method: 'POST', body })
}
