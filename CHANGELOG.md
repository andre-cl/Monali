# Changelog

Todos los cambios notables se registran aquí. Formato basado en
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/); el proyecto usa
[versionado semántico](https://semver.org/lang/es/).

## [Sin publicar]

Primera publicación del código: expediente clínico con cifrado en dos capas, notas firmadas e
inmutables (NOM-004), agenda y reservas en línea, pruebas psicológicas, consentimientos, finanzas,
avisos, IA opcional y respaldos cifrados.

### Añadido

- Prototipo de Monali Lite en `lite/`: app de escritorio en Rust, sin internet y para una sola persona.
  Las notas se escriben con un editor propio: títulos, negritas, cursivas y listas a la vista, guardadas
  como Markdown. Solo para datos sintéticos: todavía no hay kit de recuperación, respaldos ni bitácora.
- Monali Lite sabe leer y escribir lo mismo que Monali: firmas de notas y adjuntos, llave de recuperación,
  sobres del expediente (también los que contestó el paciente en un link), revisión de una nota contra su
  plantilla y paquetes `.monali`. Todavía no se usa en la ventana. `make lite-muestras` regenera los dos
  paquetes sintéticos con los que cada programa comprueba que abre los del otro.
