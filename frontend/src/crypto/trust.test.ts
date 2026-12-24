// @vitest-environment node
import sodium from 'libsodium-wrappers-sumo'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ready, seal } from './envelope'
import { b64e, newKeypair } from './keys'
import { grantMessage, publicKeyMessage, sign, signPublic } from './signing'
import { TrustError, pinMode, trustedPublic, verifyGrant, type SignedGrant, type TrustContext } from './trust'

let admin: { publicKey: Uint8Array; privateKey: Uint8Array }
let me: { publicKey: Uint8Array; privateKey: Uint8Array }
const orgKey = new Uint8Array(32).fill(3)
const server = () => sodium.crypto_sign_seed_keypair(new Uint8Array(32).fill(9))

beforeAll(async () => {
  await ready
  admin = newKeypair()
  me = newKeypair()
})
beforeEach(() => {
  // Entorno node (libsodium y jsdom no comparten Uint8Array): un localStorage mínimo.
  const store = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    clear: () => store.clear(),
  })
})

function grant(signer: 'admin' | 'servidor' | null, recipient = 7): SignedGrant {
  const sobre = seal(me.publicKey, 'org:1:2', orgKey)
  const message = grantMessage('org:1:2', recipient, sobre)
  const firma =
    signer === 'admin'
      ? b64e(sign(admin.privateKey, message))
      : signer === 'servidor'
        ? b64e(sodium.crypto_sign_detached(message, server().privateKey))
        : null
  return {
    key_id: 'org:1:2',
    sobre: b64e(sobre),
    firma,
    firmado_por: signer === 'admin' ? 1 : null,
    firmante_publica: signer === 'admin' ? b64e(signPublic(admin.privateKey)) : null,
  }
}

const ctx = (encryption: TrustContext['encryption']): TrustContext => ({
  recipientId: 7,
  encryption,
  serverSignPublic: b64e(server().publicKey),
  ownSignPublic: b64e(signPublic(me.privateKey)),
})

const code = (fn: () => void) => {
  try {
    fn()
    return 'ok'
  } catch (e) {
    return (e as TrustError).code
  }
}

describe('verificar entregas antes de usar una llave', () => {
  it('firmada por una persona: vale en ambos modos', () => {
    expect(code(() => verifyGrant(grant('admin'), ctx('e2e')))).toBe('ok')
    expect(code(() => verifyGrant(grant('admin'), ctx('standard')))).toBe('ok')
  })

  it('firmada por el servidor: solo en modo estándar', () => {
    expect(code(() => verifyGrant(grant('servidor'), ctx('standard')))).toBe('ok')
    expect(code(() => verifyGrant(grant('servidor'), ctx('e2e')))).toBe('sin_firma')
  })

  it('sin firma, para otra persona o con el sobre cambiado: no', () => {
    expect(code(() => verifyGrant(grant(null), ctx('standard')))).toBe('sin_firma')
    expect(code(() => verifyGrant(grant('admin', 8), ctx('e2e')))).toBe('firma')
    const tampered = { ...grant('admin'), sobre: grant('admin').sobre.replace(/.$/, 'A') }
    expect(code(() => verifyGrant(tampered, ctx('e2e')))).toBe('firma')
  })

  it('si la llave de firma de alguien cambia, avisa (TOFU)', () => {
    verifyGrant(grant('admin'), ctx('e2e'))
    const impostor = newKeypair()
    const sobre = seal(me.publicKey, 'org:1:2', orgKey)
    const forged: SignedGrant = {
      key_id: 'org:1:2',
      sobre: b64e(sobre),
      firma: b64e(sign(impostor.privateKey, grantMessage('org:1:2', 7, sobre))),
      firmado_por: 1, // dice ser el mismo administrador
      firmante_publica: b64e(signPublic(impostor.privateKey)),
    }
    expect(code(() => verifyGrant(forged, ctx('e2e')))).toBe('huella_cambio')
  })
})

describe('el modo E2E se recuerda en el navegador', () => {
  it('una vez visto E2E, el servidor ya no puede decir que es estándar', () => {
    expect(pinMode('standard')).toBe('standard')
    expect(pinMode('e2e')).toBe('e2e')
    expect(pinMode('standard')).toBe('e2e')
    expect(pinMode(null)).toBe('e2e')
    // Y con eso una entrega firmada por el servidor deja de valer.
    expect(code(() => verifyGrant(grant('servidor'), ctx(pinMode('standard'))))).toBe('sin_firma')
  })

  it('sin almacenamiento, usa lo que diga el servidor', () => {
    vi.stubGlobal('localStorage', undefined)
    expect(pinMode('standard')).toBe('standard')
  })
})

describe('una entrega firmada por mí mismo', () => {
  it('se verifica con mi llave, no con la pública que mande el servidor', () => {
    const impostor = newKeypair()
    const sobre = seal(me.publicKey, 'org:1:2', orgKey)
    const forged: SignedGrant = {
      key_id: 'org:1:2',
      sobre: b64e(sobre),
      firma: b64e(sign(impostor.privateKey, grantMessage('org:1:2', 7, sobre))),
      firmado_por: 7, // "la firmaste tú"
      firmante_publica: b64e(signPublic(impostor.privateKey)),
    }
    expect(code(() => verifyGrant(forged, ctx('e2e')))).toBe('huella_cambio')
    const mine: SignedGrant = {
      ...forged,
      firma: b64e(sign(me.privateKey, grantMessage('org:1:2', 7, sobre))),
      firmante_publica: b64e(signPublic(me.privateKey)),
    }
    expect(code(() => verifyGrant(mine, ctx('e2e')))).toBe('ok')
  })
})

describe('a quién se le sella una llave', () => {
  const colleague = (keys = admin, signer = admin) => ({
    usuario: 1,
    publica: b64e(keys.publicKey),
    firma: b64e(signPublic(signer.privateKey)),
    publica_firma: b64e(sign(signer.privateKey, publicKeyMessage(keys.publicKey))),
  })

  it('solo a una pública firmada por la llave de firma de esa persona', () => {
    expect(trustedPublic(colleague())).toEqual(admin.publicKey)
    // Cambiaron la pública en la base pero no pueden firmarla con la llave de firma del colega.
    const swapped = { ...colleague(), publica: b64e(newKeypair().publicKey) }
    expect(code(() => trustedPublic(swapped))).toBe('publica')
    expect(code(() => trustedPublic({ ...colleague(), publica_firma: null }))).toBe('publica')
  })

  it('si además cambian su llave de firma, se nota por la huella fijada', () => {
    trustedPublic(colleague())
    const impostor = newKeypair()
    expect(code(() => trustedPublic(colleague(impostor, impostor)))).toBe('huella_cambio')
  })
})
