/**
 * Llavero del navegador: la privada X25519 y la llave de organización ya abiertas. Viven
 * SOLO en memoria (nada en localStorage ni IndexedDB). Recargar la página o el bloqueo por
 * inactividad las borran, y hay que volver a escribir la contraseña.
 */
import sodium from 'libsodium-wrappers-sumo'

import { decrypt, openSealed } from './envelope'
import { PRIVATE_KEY_CONTEXT, WRAP, b64d, b64e, deriveMaster, subkey } from './keys'
import { fingerprint, signPublic } from './signing'
import { TrustError, pinMode, verifyGrant, type SignedGrant, type TrustContext, type TrustErrorCode } from './trust'

/** Respuesta de GET /api/crypto/llaves. */
export interface KeysResponse {
  usuario: number
  publica: string
  firma_publica: string | null // nula en cuentas anteriores a 6c: hay que subirla
  publica_firma: string | null // nula en cuentas anteriores a la revisión de fases 1-3: igual
  firma_servidor: string
  cifrado: 'standard' | 'e2e' | null
  privada: string
  recuperacion: string
  kdf: { salt: string; ops: number; mem: number }
  organizacion: SignedGrant | null
}

interface Unlocked {
  userId: number
  publicKey: Uint8Array
  privateKey: Uint8Array
  org: { keyId: string; key: Uint8Array } | null
  // Por qué no se abrió la llave de organización (firma inválida, huella cambiada…).
  orgIssue: TrustErrorCode | null
  // Con qué verificar las demás entregas (las de expediente).
  trust: TrustContext
}

let state: Unlocked | null = null
const listeners = new Set<() => void>()
const notify = () => listeners.forEach((l) => l())

function unlockWithMaster(master: Uint8Array, keys: KeysResponse): void {
  const publicKey = b64d(keys.publica)
  const privateKey = decrypt(subkey(master, WRAP), b64d(keys.privada), PRIVATE_KEY_CONTEXT)
  const trust: TrustContext = {
    recipientId: keys.usuario,
    encryption: pinMode(keys.cifrado),
    serverSignPublic: keys.firma_servidor,
    ownSignPublic: b64e(signPublic(privateKey)),
  }
  let org: Unlocked['org'] = null
  let orgIssue: TrustErrorCode | null = null
  if (keys.organizacion) {
    try {
      // Primero la firma: una llave que no podemos atribuir a nadie de confianza no se usa.
      verifyGrant(keys.organizacion, trust)
      org = { keyId: keys.organizacion.key_id, key: openSealed(publicKey, privateKey, b64d(keys.organizacion.sobre)) }
    } catch (error) {
      if (!(error instanceof TrustError)) throw error
      orgIssue = error.code
    }
  }
  lock()
  state = { userId: keys.usuario, publicKey, privateKey, org, orgIssue, trust }
  notify()
}

function unlockWithPassword(password: string, keys: KeysResponse): void {
  unlockWithMaster(deriveMaster(password, b64d(keys.kdf.salt), keys.kdf.ops, keys.kdf.mem), keys)
}

function lock(): void {
  if (state) {
    sodium.memzero(state.privateKey)
    if (state.org) sodium.memzero(state.org.key)
    state = null
    notify()
  }
}

export const keyring = {
  unlockWithMaster,
  unlockWithPassword,
  lock,
  isUnlocked: () => state !== null,
  current: () => state,
  orgKey: () => state?.org ?? null,
  orgIssue: () => state?.orgIssue ?? null,
  /** Un problema de confianza encontrado después de abrir (p. ej. al crear la primera llave). */
  flag(code: TrustErrorCode) {
    if (state) {
      state.orgIssue = code
      notify()
    }
  },
  /** Mi huella, para compararla en persona. */
  fingerprint: () => (state ? fingerprint(signPublic(state.privateKey)) : null),
  subscribe(listener: () => void) {
    listeners.add(listener)
    return () => listeners.delete(listener)
  },
}
