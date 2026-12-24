import sodium from 'libsodium-wrappers-sumo'
import { describe, expect, it } from 'vitest'

import { ready } from '../crypto/envelope'
import { solveAltcha } from './altcha'

describe('solveAltcha', () => {
  it('encuentra el número y arma el payload que verifica el servidor', async () => {
    await ready
    const salt = 'abc?expires=1&'
    const challenge = sodium.to_hex(sodium.crypto_hash_sha256(salt + 1234))
    const payload = await solveAltcha({ algorithm: 'SHA-256', challenge, maxNumber: 5000, salt, signature: 'firma' })
    expect(JSON.parse(atob(payload!))).toEqual({ algorithm: 'SHA-256', challenge, number: 1234, salt, signature: 'firma' })
  })

  it('devuelve null si el reto no tiene solución', async () => {
    expect(await solveAltcha({ algorithm: 'SHA-256', challenge: '00', maxNumber: 10, salt: 's', signature: 'f' })).toBeNull()
  })
})
