/** Solo para pruebas: lee un ZIP como lo haría un descompresor y comprueba cada CRC. */
import { expect } from 'vitest'

import { crc32 } from './zip'

/** Lee el directorio central como lo haría un descompresor: nombre -> contenido. */
export async function leerZip(blob: Blob): Promise<Map<string, Uint8Array>> {
  const b = new Uint8Array(await blob.arrayBuffer())
  const v = new DataView(b.buffer)
  const fin = b.length - 22
  expect(v.getUint32(fin, true)).toBe(0x06054b50)
  let total = v.getUint16(fin + 10, true)
  let pos = v.getUint32(fin + 16, true)
  if (total === 0xffff) {
    const z64 = Number(v.getBigUint64(fin - 20 + 8, true))
    expect(v.getUint32(z64, true)).toBe(0x06064b50)
    total = Number(v.getBigUint64(z64 + 32, true))
    pos = Number(v.getBigUint64(z64 + 48, true))
  }
  const out = new Map<string, Uint8Array>()
  for (let i = 0; i < total; i++) {
    expect(v.getUint32(pos, true)).toBe(0x02014b50)
    const crc = v.getUint32(pos + 16, true)
    const size = v.getUint32(pos + 24, true)
    const [n, x] = [v.getUint16(pos + 28, true), v.getUint16(pos + 30, true)]
    const nombre = new TextDecoder().decode(b.subarray(pos + 46, pos + 46 + n))
    const local = v.getUint32(pos + 42, true)
    const datos = b.slice(local + 30 + v.getUint16(local + 26, true), local + 30 + v.getUint16(local + 26, true) + size)
    expect(crc32(datos)).toBe(crc)
    out.set(nombre, datos)
    pos += 46 + n + x
  }
  return out
}
