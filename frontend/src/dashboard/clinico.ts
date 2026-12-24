// Estadísticas clínicas del panel (fase 11g). Se calculan aquí, sobre lo que este navegador
// descifró: la capa B nunca se agrega en el servidor.

export interface Diagnostico {
  codigo: string
  descripcion: string
}

/** Los diagnósticos más frecuentes: cada código cuenta una vez por expediente. */
export function contarDiagnosticos(porExpediente: Diagnostico[][], tope = 10): (Diagnostico & { n: number })[] {
  const cuenta = new Map<string, Diagnostico & { n: number }>()
  for (const lista of porExpediente) {
    for (const codigo of new Set(lista.map((d) => d.codigo))) {
      const previo = cuenta.get(codigo)
      cuenta.set(codigo, previo ? { ...previo, n: previo.n + 1 } : { ...lista.find((x) => x.codigo === codigo)!, n: 1 })
    }
  }
  return [...cuenta.values()].sort((a, b) => b.n - a.n || a.codigo.localeCompare(b.codigo)).slice(0, tope)
}

export interface Puntajes {
  prueba: number
  fecha: string
  puntajes: Record<string, { puntaje: number; corte: number | null }>
}

/** 'AAAA-MM' en la hora local: una prueba del 1 de marzo a las 0:30 cuenta en marzo. */
const mesDe = (fecha: string) => {
  const d = new Date(fecha)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

/** Por prueba y escala, el puntaje promedio de cada mes con resultados, del más viejo al más nuevo. */
export function evolucionPromedio(resultados: Puntajes[]) {
  const suma = new Map<string, { prueba: number; escala: string; meses: Map<string, { total: number; n: number }> }>()
  for (const r of resultados) {
    for (const [escala, { puntaje }] of Object.entries(r.puntajes)) {
      const clave = `${r.prueba}:${escala}`
      const serie = suma.get(clave) ?? { prueba: r.prueba, escala, meses: new Map() }
      const mes = serie.meses.get(mesDe(r.fecha)) ?? { total: 0, n: 0 }
      serie.meses.set(mesDe(r.fecha), { total: mes.total + puntaje, n: mes.n + 1 })
      suma.set(clave, serie)
    }
  }
  return [...suma.values()]
    .sort((a, b) => a.prueba - b.prueba || a.escala.localeCompare(b.escala))
    .map(({ prueba, escala, meses }) => ({
      prueba,
      escala,
      meses: [...meses.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([mes, { total, n }]) => ({ mes, promedio: total / n, n })),
    }))
}
