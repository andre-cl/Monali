import { describe, expect, it } from 'vitest'

import { contarDiagnosticos, evolucionPromedio } from './clinico'

describe('estadísticas clínicas', () => {
  it('cuenta cada diagnóstico una vez por expediente y ordena por frecuencia', () => {
    const f32 = { codigo: 'F32.1', descripcion: 'Episodio depresivo moderado' }
    const f41 = { codigo: 'F41.1', descripcion: 'Ansiedad generalizada' }
    expect(contarDiagnosticos([[f41, f32], [f32, f32], [], [f41], [f32]])).toEqual([
      { ...f32, n: 3 },
      { ...f41, n: 2 },
    ])
  })

  it('a lo más los 10 primeros; empate por código', () => {
    const muchos = Array.from({ length: 12 }, (_, i) => [{ codigo: `F${10 + i}`, descripcion: '' }])
    const top = contarDiagnosticos(muchos)
    expect(top).toHaveLength(10)
    expect(top[0].codigo).toBe('F10')
  })

  it('promedia por mes cada escala de cada prueba, del mes más viejo al más nuevo', () => {
    const r = (prueba: number, fecha: string, total: number) => ({ prueba, fecha, puntajes: { total: { puntaje: total, corte: null } } })
    const out = evolucionPromedio([r(1, '2026-03-05T10:00:00Z', 10), r(1, '2026-02-01T10:00:00Z', 4), r(1, '2026-03-20T10:00:00Z', 6), r(2, '2026-03-01T10:00:00Z', 1)])
    expect(out).toEqual([
      { prueba: 1, escala: 'total', meses: [{ mes: '2026-02', promedio: 4, n: 1 }, { mes: '2026-03', promedio: 8, n: 2 }] },
      { prueba: 2, escala: 'total', meses: [{ mes: '2026-03', promedio: 1, n: 1 }] },
    ])
  })
})
