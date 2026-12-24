// @vitest-environment node
import { describe, expect, it } from 'vitest'

import { leerZip as leer } from './leerZip'
import { crc32, zip } from './zip'

const enc = new TextEncoder()

describe('zip', () => {
  it('crc32 conocido', () => {
    expect(crc32(enc.encode('123456789'))).toBe(0xcbf43926)
  })

  it('las entradas salen con su nombre UTF-8 y su contenido', async () => {
    const leido = await leer(zip([['notas/sesión.md', enc.encode('# Hola')], ['vacío', new Uint8Array()]]))
    expect([...leido.keys()]).toEqual(['notas/sesión.md', 'vacío'])
    expect(new TextDecoder().decode(leido.get('notas/sesión.md'))).toBe('# Hola')
  })

  it('más de 65 535 entradas usa ZIP64', async () => {
    const muchas = Array.from({ length: 70_000 }, (_v, i): [string, Uint8Array] => [`n/${i}.md`, enc.encode(String(i))])
    const leido = await leer(zip(muchas))
    expect(leido.size).toBe(70_000)
    expect(new TextDecoder().decode(leido.get('n/69999.md'))).toBe('69999')
  })
})
