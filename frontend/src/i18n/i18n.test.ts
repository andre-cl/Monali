import { describe, expect, it } from 'vitest'

import en from './locales/en.json'
import es from './locales/es-MX.json'

const keys = (obj: object, prefix = ''): string[] =>
  Object.entries(obj).flatMap(([k, v]) =>
    typeof v === 'object' && v !== null ? keys(v as object, `${prefix}${k}.`) : [`${prefix}${k}`],
  )

describe('catálogos de idioma', () => {
  it('inglés tiene exactamente las mismas claves que español', () => {
    expect(keys(en).sort()).toEqual(keys(es).sort())
  })

  it('ningún texto queda vacío', () => {
    const leaves = (obj: object): string[] =>
      Object.values(obj).flatMap((v) => (typeof v === 'object' && v !== null ? leaves(v as object) : [v as string]))
    expect([...leaves(es), ...leaves(en)].every((v) => v.trim().length > 0)).toBe(true)
  })
})
