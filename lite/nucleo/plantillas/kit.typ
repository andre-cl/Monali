// La llave de recuperación impresa: cada grupo lleva su número, para teclearlos en orden.
#import "/monali.typ": *
#show: monali

#block(datos.para_que)
#block(breakable: false, inset: (y: 1em), grid(
  columns: (1fr, 1fr, 1fr, 1fr),
  column-gutter: 0.8em,
  row-gutter: 0.8em,
  ..datos.grupos.enumerate().map(((i, grupo)) => box(width: 100%, inset: 0.7em, stroke: 0.5pt + linea, {
    text(size: 8pt, fill: suave, str(i + 1))
    h(0.8em)
    text(size: 15pt, weight: "bold", tracking: 0.12em, grupo)
  }))
))
#block(datos.como)
#block(strong(datos.sin))
