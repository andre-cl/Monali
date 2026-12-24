import { describe, expect, it, vi } from 'vitest'

vi.mock('../api/client', () => ({ api: async () => ({ ops: 1, mem: 8192 }) }))

import { newBundle } from './newAccount'

describe('parámetros de Argon2id para una cuenta nueva', () => {
  it('no acepta unos más débiles que el mínimo, aunque los mande el servidor', async () => {
    await expect(newBundle('una frase larga')).rejects.toThrow('kdf')
  })
})
