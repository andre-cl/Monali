/**
 * Confianza en las entregas de llaves. Antes de usar una llave entregada:
 * - firmada por el servidor (firmado_por nulo): solo vale en modo estándar, con su llave;
 * - firmada por una persona: su pública de firma la manda el servidor, así que la fijamos la
 *   primera vez que la vemos (TOFU) y si un día cambia, avisamos en vez de usarla.
 * La huella (fingerprint) es lo que dos personas comparan en voz alta para cerrar el círculo.
 * El modo E2E también se fija: si el servidor un día dice "estándar", no se le cree.
 */
import { b64d } from './keys'
import { grantMessage, publicKeyMessage, verify } from './signing'

export type TrustErrorCode = 'sin_firma' | 'firma' | 'huella_cambio' | 'destinatarios' | 'publica'

export class TrustError extends Error {
  readonly code: TrustErrorCode
  constructor(code: TrustErrorCode) {
    super(code)
    this.name = 'TrustError'
    this.code = code
  }
}

export interface SignedGrant {
  key_id: string
  sobre: string
  firma: string | null
  firmado_por: number | null
  firmante_publica: string | null
}

export interface TrustContext {
  recipientId: number
  encryption: 'standard' | 'e2e' | null
  serverSignPublic: string
  // Mi pública de firma, derivada aquí: lo que firmé yo no se verifica con lo que diga el servidor.
  ownSignPublic: string
}

const STORE = 'monali.firmas-conocidas'
const MODE = 'monali.modo'

/** El modo con que verificar. Una vez visto E2E se queda E2E: la API no tiene camino de
 * regreso a estándar, así que un "estándar" posterior solo puede venir de la base alterada. */
export function pinMode(fromServer: TrustContext['encryption']): TrustContext['encryption'] {
  try {
    if (localStorage.getItem(MODE) === 'e2e') return 'e2e'
    if (fromServer === 'e2e') localStorage.setItem(MODE, 'e2e')
  } catch {
    // sin almacenamiento (navegación privada): solo vale lo que diga el servidor
  }
  return fromServer
}

function pinned(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(STORE) ?? '{}') as Record<string, string>
  } catch {
    return {}
  }
}

/** Fija la pública de firma de una persona; si ya teníamos otra, es un cambio sospechoso. */
export function pinSigner(userId: number, signPublic: string): void {
  const known = pinned()
  const previous = known[String(userId)]
  if (previous && previous !== signPublic) throw new TrustError('huella_cambio')
  if (!previous) {
    try {
      localStorage.setItem(STORE, JSON.stringify({ ...known, [userId]: signPublic }))
    } catch {
      // sin almacenamiento (navegación privada): se verifica la firma, pero no se recuerda
    }
  }
}

export function verifyGrant(grant: SignedGrant, ctx: TrustContext): void {
  if (!grant.firma) throw new TrustError('sin_firma')
  const message = grantMessage(grant.key_id, ctx.recipientId, b64d(grant.sobre))
  if (grant.firmado_por === null) {
    // El servidor solo puede responder por una entrega en modo estándar (ya tiene las llaves).
    if (ctx.encryption !== 'standard') throw new TrustError('sin_firma')
    if (!verify(b64d(ctx.serverSignPublic), message, b64d(grant.firma))) throw new TrustError('firma')
    return
  }
  if (!grant.firmante_publica) throw new TrustError('sin_firma')
  if (grant.firmado_por === ctx.recipientId && grant.firmante_publica !== ctx.ownSignPublic) {
    throw new TrustError('huella_cambio')
  }
  pinSigner(grant.firmado_por, grant.firmante_publica)
  if (!verify(b64d(grant.firmante_publica), message, b64d(grant.firma))) throw new TrustError('firma')
}

/** Lo que manda el servidor de alguien a quien vamos a entregarle una llave. */
export interface Recipient {
  usuario: number
  publica: string
  firma: string | null
  publica_firma: string | null
}

/** Su pública X25519, solo si la firmó su llave de firma (fijada por TOFU y comparable por
 * huella). Si no, alguien pudo cambiarla en la base y la llave se sellaría para otro. */
export function trustedPublic(r: Recipient): Uint8Array {
  if (!r.firma || !r.publica_firma) throw new TrustError('publica')
  pinSigner(r.usuario, r.firma)
  const publicKey = b64d(r.publica)
  if (!verify(b64d(r.firma), publicKeyMessage(publicKey), b64d(r.publica_firma))) throw new TrustError('publica')
  return publicKey
}
