// @vitest-environment node
import { beforeAll, describe, expect, it } from 'vitest'

import { openSealed, ready } from './envelope'
import { b64d, b64e, newKeypair } from './keys'
import { firstOrgKey } from './orgBootstrap'
import { signPublic } from './signing'
import { TrustError, verifyGrant } from './trust'

beforeAll(async () => {
  await ready
})

describe('primera llave de organización en E2E', () => {
  it('la entrega para cada miembro va firmada por quien la crea y abre la misma llave', () => {
    const me = newKeypair()
    const state = { organizacion: 4, miembros: [{ usuario: 9, publica: b64e(me.publicKey) }] }
    const { key, body } = firstOrgKey(state, me.privateKey, 9)
    expect(body.key_id).toMatch(/^org:4:[0-9a-f]{12}$/)
    expect(body.expedientes).toEqual({})
    const grant = {
      key_id: body.key_id,
      sobre: body.entregas['9'],
      firma: body.firmas['9'],
      firmado_por: 9,
      firmante_publica: b64e(signPublic(me.privateKey)),
    }
    expect(() => verifyGrant(grant, { recipientId: 9, encryption: 'e2e', serverSignPublic: '', ownSignPublic: b64e(signPublic(me.privateKey)) })).not.toThrow()
    expect(openSealed(me.publicKey, me.privateKey, b64d(grant.sobre))).toEqual(key)
  })

  it('si el servidor lista a alguien más, no sella nada (pudieron meterlo en la base)', () => {
    const me = newKeypair()
    const intruder = newKeypair()
    const state = {
      organizacion: 4,
      miembros: [
        { usuario: 9, publica: b64e(me.publicKey) },
        { usuario: 66, publica: b64e(intruder.publicKey) },
      ],
    }
    expect(() => firstOrgKey(state, me.privateKey, 9)).toThrow(TrustError)
  })

  it('se sella a mi pública calculada aquí, no a la que diga el servidor', () => {
    const me = newKeypair()
    const intruder = newKeypair()
    const state = { organizacion: 4, miembros: [{ usuario: 9, publica: b64e(intruder.publicKey) }] }
    const { key, body } = firstOrgKey(state, me.privateKey, 9)
    expect(openSealed(me.publicKey, me.privateKey, b64d(body.entregas['9']))).toEqual(key)
  })
})
