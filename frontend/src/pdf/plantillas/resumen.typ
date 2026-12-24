// Resumen: ficha, diagnósticos y medicación vigentes, e índice de notas sin su contenido.
#import "/monali.typ": *
#show: monali

#for p in datos.pacientes { ficha(p) }
#for s in datos.secciones { seccion(s) }
#if datos.indice.len() > 0 {
  heading(level: 2, tx.notas)
  table(
    columns: (auto, 1fr, auto),
    stroke: 0.5pt + linea,
    table.header(strong(tx.fecha), strong(tx.plantilla), strong(tx.firma)),
    ..datos.indice.map(i => (i.fecha, i.plantilla, i.firma)).flatten(),
  )
}
