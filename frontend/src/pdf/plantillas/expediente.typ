// El expediente completo: ficha, secciones vigentes y todas las notas firmadas.
#import "/monali.typ": *
#show: monali

#for p in datos.pacientes { ficha(p) }
#for s in datos.secciones { seccion(s) }
#if datos.notas.len() > 0 {
  heading(level: 2, tx.notas)
  for n in datos.notas { nota(n) }
}
