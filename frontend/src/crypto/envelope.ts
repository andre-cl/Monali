/**
 * Sobre cifrado v1, idéntico a backend/apps/crypto/envelope.py (léelo ahí, está explicado).
 *
 *   version(1) | alg(1) | len(key_id)(1) | key_id(ascii) | nonce(24, solo alg 1) | ciphertext
 *
 * La sealed box (alg 2) lleva la cabecera también dentro del texto cifrado y se compara
 * al abrir, porque no admite AAD.
 *
 * Llama `await ready` una vez antes de usar cualquier función.
 */
import sodium from 'libsodium-wrappers-sumo'

export const ready = sodium.ready

export const VERSION = 1
export const ALG_AEAD = 1
export const ALG_SEALED = 2
export const KEY_BYTES = 32
export const NONCE_BYTES = 24
const MIN_BODY: Record<number, number> = { [ALG_AEAD]: NONCE_BYTES + 16, [ALG_SEALED]: 48 }

export type CryptoErrorCode =
  | 'formato'
  | 'version_desconocida'
  | 'algoritmo_desconocido'
  | 'algoritmo_incorrecto'
  | 'autenticacion'

export class CryptoError extends Error {
  readonly code: CryptoErrorCode
  constructor(code: CryptoErrorCode) {
    super(code)
    this.code = code
  }
}

export interface Envelope {
  alg: number
  keyId: string
  header: Uint8Array
  nonce: Uint8Array
  ciphertext: Uint8Array
}

const utf8 = (text: string) => new TextEncoder().encode(text)

function header(alg: number, keyId: string): Uint8Array {
  if (!/^[\x20-\x7e]{1,255}$/.test(keyId)) {
    throw new RangeError('key_id debe tener entre 1 y 255 caracteres ASCII.')
  }
  return new Uint8Array([VERSION, alg, keyId.length, ...utf8(keyId)])
}

const concat = (...parts: Uint8Array[]) => {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0))
  let offset = 0
  for (const part of parts) {
    out.set(part, offset)
    offset += part.length
  }
  return out
}

export function parse(data: Uint8Array): Envelope {
  if (data.length < 3) throw new CryptoError('formato')
  if (data[0] !== VERSION) throw new CryptoError('version_desconocida')
  const alg = data[1]
  if (!(alg in MIN_BODY)) throw new CryptoError('algoritmo_desconocido')
  const end = 3 + data[2]
  if (data[2] === 0 || data.length < end + MIN_BODY[alg]) throw new CryptoError('formato')
  const keyBytes = data.subarray(3, end)
  if (keyBytes.some((byte) => byte < 0x20 || byte > 0x7e)) throw new CryptoError('formato')
  const nonceEnd = end + (alg === ALG_AEAD ? NONCE_BYTES : 0)
  return {
    alg,
    keyId: new TextDecoder().decode(keyBytes),
    header: data.subarray(0, end),
    nonce: data.subarray(end, nonceEnd),
    ciphertext: data.subarray(nonceEnd),
  }
}

export const keyId = (data: Uint8Array) => parse(data).keyId

export function encrypt(
  key: Uint8Array,
  keyId: string,
  plaintext: Uint8Array,
  context = '',
  nonce: Uint8Array = sodium.randombytes_buf(NONCE_BYTES),
): Uint8Array {
  if (key.length !== KEY_BYTES) throw new RangeError('La llave debe medir 32 bytes.')
  const head = header(ALG_AEAD, keyId)
  const aad = concat(head, utf8(context))
  const ciphertext = sodium.crypto_aead_xchacha20poly1305_ietf_encrypt(plaintext, aad, null, nonce, key)
  return concat(head, nonce, ciphertext)
}

export function decrypt(key: Uint8Array, data: Uint8Array, context = ''): Uint8Array {
  const env = parse(data)
  if (env.alg !== ALG_AEAD) throw new CryptoError('algoritmo_incorrecto')
  try {
    const aad = concat(env.header, utf8(context))
    return sodium.crypto_aead_xchacha20poly1305_ietf_decrypt(null, env.ciphertext, aad, env.nonce, key)
  } catch {
    throw new CryptoError('autenticacion')
  }
}

export function seal(publicKey: Uint8Array, keyId: string, plaintext: Uint8Array): Uint8Array {
  const head = header(ALG_SEALED, keyId)
  return concat(head, sodium.crypto_box_seal(concat(head, plaintext), publicKey))
}

export function openSealed(publicKey: Uint8Array, secretKey: Uint8Array, data: Uint8Array): Uint8Array {
  const env = parse(data)
  if (env.alg !== ALG_SEALED) throw new CryptoError('algoritmo_incorrecto')
  let opened: Uint8Array
  try {
    opened = sodium.crypto_box_seal_open(env.ciphertext, publicKey, secretKey)
  } catch {
    throw new CryptoError('autenticacion')
  }
  // Le cambiaron la cabecera (key_id) por fuera.
  const head = env.header
  if (opened.length < head.length || head.some((byte, i) => opened[i] !== byte)) {
    throw new CryptoError('autenticacion')
  }
  return opened.subarray(head.length)
}
