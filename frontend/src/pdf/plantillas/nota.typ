// Una nota firmada con sus anexos; el pie lleva el hash de su firma.
#import "/monali.typ": *
#show: monali.with(hash: datos.notas.first().sha256)

#for p in datos.pacientes { ficha(p) }
#for n in datos.notas { nota(n) }
