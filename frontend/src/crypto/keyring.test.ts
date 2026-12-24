// @vitest-environment node
import sodium from 'libsodium-wrappers-sumo'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { ready, seal } from './envelope'
import { accessKey, b64d, b64e, buildUserBundle, decodeRecovery, deriveMaster, openWithRecovery, rewrapPrivateKey } from './keys'
import { keyring, type KeysResponse } from './keyring'
import { grantMessage } from './signing'

const buildAccess = (password: string) => accessKey(deriveMaster(password, b64d(response.kdf.salt), 1, 8192))

const PASSWORD = 'una frase larga para las pruebas 2026'
let response: KeysResponse
let recoveryText: string
const orgKey = new Uint8Array(32).fill(7)

beforeAll(async () => {
  await ready
  const built = buildUserBundle(PASSWORD, 1, 8192)
  recoveryText = built.recoveryText
  const b = built.bundle
  const sobre = seal(b64d(b.publica), 'org:1:1', orgKey)
  const server = sodium.crypto_sign_seed_keypair(new Uint8Array(32).fill(5))
  response = {
    usuario: 7,
    publica: b.publica,
    firma_publica: b.firma_publica,
    publica_firma: b.publica_firma,
    firma_servidor: b64e(server.publicKey),
    cifrado: 'standard',
    privada: b.privada,
    recuperacion: b.recuperacion,
    kdf: b.kdf,
    organizacion: {
      key_id: 'org:1:1',
      sobre: b64e(sobre),
      firma: b64e(sodium.crypto_sign_detached(grantMessage('org:1:1', 7, sobre), server.privateKey)),
      firmado_por: null,
      firmante_publica: null,
    },
  }
})

describe('llavero en memoria', () => {
  it('abre la privada con la contraseña y la llave de organización con la privada', () => {
    const listener = vi.fn()
    const off = keyring.subscribe(listener)
    keyring.unlockWithPassword(PASSWORD, response)
    expect(keyring.isUnlocked()).toBe(true)
    expect(keyring.orgKey()).toEqual({ keyId: 'org:1:1', key: orgKey })
    expect(listener).toHaveBeenCalled()
    off()
  })

  it('una entrega de organización sin firma válida no se usa (y se dice por qué)', () => {
    keyring.unlockWithPassword(PASSWORD, { ...response, cifrado: 'e2e' }) // el servidor no vale en E2E
    expect(keyring.isUnlocked()).toBe(true)
    expect(keyring.orgKey()).toBeNull()
    expect(keyring.orgIssue()).toBe('sin_firma')
    expect(keyring.fingerprint()).toMatch(/^([0-9a-f]{4} ){7}[0-9a-f]{4}$/)
  })

  it('una contraseña equivocada no abre nada', () => {
    keyring.lock()
    expect(() => keyring.unlockWithPassword('otra contraseña cualquiera', response)).toThrow()
    expect(keyring.isUnlocked()).toBe(false)
  })

  it('el login reutiliza la llave ya derivada (no deriva dos veces)', () => {
    const master = deriveMaster(PASSWORD, b64d(response.kdf.salt), 1, 8192)
    keyring.unlockWithMaster(master, response)
    expect(keyring.isUnlocked()).toBe(true)
  })

  it('bloquear borra las llaves de la memoria', () => {
    keyring.unlockWithPassword(PASSWORD, response)
    const keys = keyring.current()!
    keyring.lock()
    expect(keyring.isUnlocked()).toBe(false)
    expect(keyring.current()).toBeNull()
    expect(keys.privateKey.every((b) => b === 0)).toBe(true) // memzero
  })

  it('el kit abre la misma privada y un paquete nuevo conserva la pública', () => {
    const { publicKey, privateKey } = openWithRecovery(decodeRecovery(recoveryText), b64d(response.recuperacion))
    expect(b64e(publicKey)).toBe(response.publica)
    const renewed = buildUserBundle('otra frase larga distinta 2026', 1, 8192, { publicKey, privateKey })
    expect(renewed.bundle.publica).toBe(response.publica)
    expect(renewed.recoveryText).not.toBe(recoveryText)
  })

  it('cambiar la contraseña envuelve la misma privada; la vieja ya no abre (ASVS B-01)', () => {
    const NEW = 'otra frase larga distinta 2026'
    const change = rewrapPrivateKey(PASSWORD, NEW, response, 1, 8192)
    expect(change.actual).toBe(buildAccess(PASSWORD))
    const updated = { ...response, kdf: change.llaves.kdf, privada: change.llaves.privada }
    expect(updated.kdf.salt).not.toBe(response.kdf.salt)
    keyring.unlockWithPassword(PASSWORD, response)
    const before = Uint8Array.from(keyring.current()!.privateKey)
    keyring.unlockWithPassword(NEW, updated)
    expect(keyring.current()!.privateKey).toEqual(before)
    expect(() => keyring.unlockWithPassword(PASSWORD, updated)).toThrow()
    expect(() => rewrapPrivateKey('no es la actual', NEW, response, 1, 8192)).toThrow()
  })
})
