/**
 * Resuelve el reto ALTCHA v1 del servidor (fase 10b): busca el número n tal que
 * SHA-256(sal + n) = reto. Con libsodium, como todo lo criptográfico de Monali (regla 3): sin
 * el widget de npm, sin workers y sin servicios de fuera.
 */
import sodium from 'libsodium-wrappers-sumo'

import { ready } from '../crypto/envelope'

export interface Challenge {
  algorithm: string
  challenge: string
  maxNumber: number
  salt: string
  signature: string
}

/** El payload en base64 que espera el servidor, o null si no hay solución (reto alterado). */
export async function solveAltcha(c: Challenge): Promise<string | null> {
  await ready
  for (let n = 0; n <= c.maxNumber; n++) {
    if (sodium.to_hex(sodium.crypto_hash_sha256(c.salt + n)) === c.challenge) {
      const payload = { algorithm: c.algorithm, challenge: c.challenge, number: n, salt: c.salt, signature: c.signature }
      return btoa(JSON.stringify(payload))
    }
  }
  return null
}
