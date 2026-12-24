/**
 * ZIP sin compresión (método 0) para la copia abierta (fase 12a). PDF y adjuntos ya
 * vienen comprimidos; el texto pesa poco. Usa ZIP64 solo cuando hace falta: más de 65 535
 * entradas o más de 4 GiB antes del directorio central.
 */
const U32 = 0xffffffff
const U16 = 0xffff

const TABLA = (() => {
  const t = new Uint32Array(256)
  for (let n = 0; n < 256; n++) {
    let c = n
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    t[n] = c >>> 0
  }
  return t
})()

export function crc32(datos: Uint8Array): number {
  let c = U32
  for (const b of datos) c = TABLA[(c ^ b) & 0xff] ^ (c >>> 8)
  return (c ^ U32) >>> 0
}

function dos(fecha: Date): [number, number] {
  const hora = (fecha.getHours() << 11) | (fecha.getMinutes() << 5) | (fecha.getSeconds() >> 1)
  const dia = ((fecha.getFullYear() - 1980) << 9) | ((fecha.getMonth() + 1) << 5) | fecha.getDate()
  return [hora, dia]
}

export function zip(entradas: [nombre: string, datos: Uint8Array][], fecha = new Date()): Blob {
  const enc = new TextEncoder()
  const [hora, dia] = dos(fecha)
  const partes: BlobPart[] = []
  const central: Uint8Array[] = []
  let offset = 0
  for (const [nombre, datos] of entradas) {
    // shortcut: una sola entrada de más de 4 GiB no cabe; el navegador tampoco la tendría en memoria.
    if (datos.length >= U32) throw new Error(`entrada demasiado grande: ${nombre}`)
    const n = enc.encode(nombre)
    const crc = crc32(datos)
    const local = new Uint8Array(30 + n.length)
    const l = new DataView(local.buffer)
    l.setUint32(0, 0x04034b50, true)
    l.setUint16(4, 45, true)
    l.setUint16(6, 0x0800, true) // nombres en UTF-8
    l.setUint16(10, hora, true)
    l.setUint16(12, dia, true)
    l.setUint32(14, crc, true)
    l.setUint32(18, datos.length, true)
    l.setUint32(22, datos.length, true)
    l.setUint16(26, n.length, true)
    local.set(n, 30)
    partes.push(local, datos as BlobPart)

    const lejos = offset >= U32
    const c = new Uint8Array(46 + n.length + (lejos ? 12 : 0))
    const v = new DataView(c.buffer)
    v.setUint32(0, 0x02014b50, true)
    v.setUint16(4, 45, true)
    v.setUint16(6, 45, true)
    v.setUint16(8, 0x0800, true)
    v.setUint16(12, hora, true)
    v.setUint16(14, dia, true)
    v.setUint32(16, crc, true)
    v.setUint32(20, datos.length, true)
    v.setUint32(24, datos.length, true)
    v.setUint16(28, n.length, true)
    v.setUint16(30, lejos ? 12 : 0, true)
    v.setUint32(42, lejos ? U32 : offset, true)
    c.set(n, 46)
    if (lejos) {
      v.setUint16(46 + n.length, 0x0001, true) // extra ZIP64: solo el offset
      v.setUint16(48 + n.length, 8, true)
      v.setBigUint64(50 + n.length, BigInt(offset), true)
    }
    central.push(c)
    offset += local.length + datos.length
  }
  const tamano = central.reduce((s, c) => s + c.length, 0)
  partes.push(...(central as BlobPart[]))
  const total = entradas.length
  const z64 = total >= U16 || offset >= U32 || tamano >= U32
  if (z64) {
    const r = new Uint8Array(56 + 20)
    const v = new DataView(r.buffer)
    v.setUint32(0, 0x06064b50, true)
    v.setBigUint64(4, 44n, true)
    v.setUint16(12, 45, true)
    v.setUint16(14, 45, true)
    v.setBigUint64(24, BigInt(total), true)
    v.setBigUint64(32, BigInt(total), true)
    v.setBigUint64(40, BigInt(tamano), true)
    v.setBigUint64(48, BigInt(offset), true)
    v.setUint32(56, 0x07064b50, true) // localizador
    v.setBigUint64(64, BigInt(offset + tamano), true)
    v.setUint32(72, 1, true)
    partes.push(r)
  }
  const fin = new Uint8Array(22)
  const f = new DataView(fin.buffer)
  f.setUint32(0, 0x06054b50, true)
  f.setUint16(8, z64 ? U16 : total, true)
  f.setUint16(10, z64 ? U16 : total, true)
  f.setUint32(12, z64 ? U32 : tamano, true)
  f.setUint32(16, z64 ? U32 : offset, true)
  partes.push(fin)
  return new Blob(partes, { type: 'application/zip' })
}
