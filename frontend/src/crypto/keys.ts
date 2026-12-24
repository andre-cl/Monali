/**
 * Derivación de llaves del lado del cliente. Espejo de backend/apps/crypto/keys.py.
 * La contraseña y la llave de cifrado nunca salen del navegador.
 */
import sodium from 'libsodium-wrappers-sumo'

import { CryptoError, KEY_BYTES, decrypt, encrypt } from './envelope'
import { signBundle } from './signing'

export const SALT_BYTES = 16
export const AUTH = 'monali:auth:v1'
export const WRAP = 'monali:wrap:v1'
export const RECOVERY = 'monali:recovery:v1'
export const PRIVATE_KEY_CONTEXT = 'user-private-key'
export const RECOVERY_QR_PREFIX = 'monali-recovery:v1:'

const utf8 = (text: string) => new TextEncoder().encode(text)
const B64 = sodium.base64_variants.URLSAFE_NO_PADDING

export const b64e = (data: Uint8Array) => sodium.to_base64(data, B64)
export function b64d(text: string): Uint8Array {
  try {
    return sodium.from_base64(text, B64)
  } catch {
    throw new CryptoError('formato')
  }
}

export const randomKey = () => sodium.randombytes_buf(KEY_BYTES)

export function newKeypair(): { publicKey: Uint8Array; privateKey: Uint8Array } {
  return sodium.crypto_box_keypair()
}

export function deriveMaster(password: string, salt: Uint8Array, ops: number, mem: number): Uint8Array {
  // NFC: la misma contraseña tecleada en distintos sistemas produce los mismos bytes.
  return sodium.crypto_pwhash(
    KEY_BYTES,
    utf8(password.normalize('NFC')),
    salt,
    ops,
    mem,
    sodium.crypto_pwhash_ALG_ARGON2ID13,
  )
}

/** BLAKE2b-256 con llave (crypto_generichash): subllaves independientes por etiqueta. */
export const subkey = (master: Uint8Array, label: string) => sodium.crypto_generichash(32, utf8(label), master)

/** Lo que se manda al servidor en lugar de la contraseña. */
export const accessKey = (master: Uint8Array) => sodium.to_hex(subkey(master, AUTH))

export const recoveryVerifier = (recoveryKey: Uint8Array) => sodium.to_hex(subkey(recoveryKey, RECOVERY))

// Base32 RFC 4648 (libsodium no lo trae; es solo codificación, no criptografía).
const ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'

export function encodeRecovery(key: Uint8Array): string {
  let bits = 0
  let value = 0
  let text = ''
  for (const byte of key) {
    value = (value << 8) | byte
    bits += 8
    while (bits >= 5) {
      text += ALPHABET[(value >>> (bits - 5)) & 31]
      bits -= 5
    }
  }
  if (bits > 0) text += ALPHABET[(value << (5 - bits)) & 31]
  return text.match(/.{1,4}/g)!.join('-')
}

export const recoveryQr = (key: Uint8Array) => RECOVERY_QR_PREFIX + encodeRecovery(key)

export function decodeRecovery(text: string): Uint8Array {
  let clean = text.trim()
  if (clean.startsWith(RECOVERY_QR_PREFIX)) clean = clean.slice(RECOVERY_QR_PREFIX.length)
  // Base32 no usa 0 ni 1: se corrigen las confusiones típicas con O e I.
  clean = clean.toUpperCase().replace(/0/g, 'O').replace(/1/g, 'I').replace(/[\s-]/g, '')
  const out: number[] = []
  let bits = 0
  let value = 0
  for (const char of clean) {
    const index = ALPHABET.indexOf(char)
    if (index < 0) throw new CryptoError('formato')
    value = (value << 5) | index
    bits += 5
    if (bits >= 8) {
      out.push((value >>> (bits - 8)) & 255)
      bits -= 8
    }
  }
  if (out.length !== KEY_BYTES) throw new CryptoError('formato')
  return new Uint8Array(out)
}

export interface UserBundle {
  kdf: { salt: string; ops: number; mem: number }
  acceso: string
  publica: string
  privada: string
  recuperacion: string
  verificador_recuperacion: string
  firma_publica: string
  firma_prueba: string
  publica_firma: string
}

/** Alta del usuario: paquete para el servidor y la llave de recuperación (solo para el kit). */
export function buildUserBundle(
  password: string,
  ops: number,
  mem: number,
  keypair: { publicKey: Uint8Array; privateKey: Uint8Array } = newKeypair(),
): { bundle: UserBundle; recoveryText: string } {
  // Recuperación: el mismo par de llaves (lo cifrado sigue abriéndose) con contraseña y kit nuevos.
  const salt = sodium.randombytes_buf(SALT_BYTES)
  const master = deriveMaster(password, salt, ops, mem)
  const { publicKey, privateKey } = keypair
  const recovery = randomKey()
  const bundle: UserBundle = {
    kdf: { salt: b64e(salt), ops, mem },
    acceso: accessKey(master),
    publica: b64e(publicKey),
    privada: b64e(encrypt(subkey(master, WRAP), 'wrap', privateKey, PRIVATE_KEY_CONTEXT)),
    recuperacion: b64e(encrypt(recovery, 'recovery', privateKey, PRIVATE_KEY_CONTEXT)),
    verificador_recuperacion: recoveryVerifier(recovery),
    ...signBundle(privateKey), // la llave de firma sale de la privada: recuperar la conserva
  }
  return { bundle, recoveryText: encodeRecovery(recovery) }
}

/**
 * Cambio de contraseña (ASVS B-01): abre la privada con la contraseña actual (lanza si no es) y la
 * vuelve a envolver con la nueva y una sal nueva. El par, la firma y el kit no cambian.
 */
export function rewrapPrivateKey(
  current: string,
  next: string,
  keys: { kdf: UserBundle['kdf']; privada: string },
  ops: number,
  mem: number,
): { actual: string; llaves: Pick<UserBundle, 'kdf' | 'acceso' | 'privada'> } {
  const oldMaster = deriveMaster(current, b64d(keys.kdf.salt), keys.kdf.ops, keys.kdf.mem)
  const privateKey = decrypt(subkey(oldMaster, WRAP), b64d(keys.privada), PRIVATE_KEY_CONTEXT)
  const salt = sodium.randombytes_buf(SALT_BYTES)
  const master = deriveMaster(next, salt, ops, mem)
  const llaves = {
    kdf: { salt: b64e(salt), ops, mem },
    acceso: accessKey(master),
    privada: b64e(encrypt(subkey(master, WRAP), 'wrap', privateKey, PRIVATE_KEY_CONTEXT)),
  }
  sodium.memzero(privateKey)
  return { actual: accessKey(oldMaster), llaves }
}

/** Abre la privada con la llave del kit de recuperación y reconstruye la pública. */
export function openWithRecovery(recoveryKey: Uint8Array, recoveryEnv: Uint8Array) {
  const privateKey = decrypt(recoveryKey, recoveryEnv, PRIVATE_KEY_CONTEXT)
  return { privateKey, publicKey: sodium.crypto_scalarmult_base(privateKey) }
}
