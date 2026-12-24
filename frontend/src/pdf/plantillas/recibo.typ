// Recibo de anticipo o pago (no fiscal). Solo datos administrativos: nada clínico.
#import "/monali.typ": *
#show: monali

#for p in datos.pacientes { ficha(p) }
#if tx.anulado != "" {
  block(above: 1.2em, strong(tx.anulado))
}
#v(1.2em)
#text(fill: suave, size: 9pt, tx.fiscal)
