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
  como Markdown. Solo para datos sintéticos.
- Monali Lite: con una llave de recuperación y un respaldo, perder la contraseña, la computadora o un
  archivo ya no es perder los expedientes.
  - Al crear la cuenta se guarda una llave de recuperación en PDF, y no hay cuenta hasta teclear un grupo de
    ella. Con esa llave se elige otra contraseña; la llave usada deja de servir. Las contraseñas se
    miden igual que en Monali, con las mismas palabras y los mismos patrones: al menos 12 caracteres y 3 de
    4 puntos.
  - Respaldos cifrados en la carpeta que se elija, a mano y solos al cerrar. Se comprueban después de
    escribirse, se conservan los últimos y se restauran en una computadora sin datos. Cada respaldo se abre
    con la contraseña o la llave que había al hacerlo.
  - Bitácora encadenada, sin nombres ni texto clínico, que se consulta, se filtra y se verifica. Detecta
    también si alguien regresó todos los datos a una copia vieja: apunta el último evento en el llavero del
    sistema, sin secretos ni nada que diga de quién es. Si el llavero no está o no contesta, se trabaja igual
    y Verificar dice que esa parte no se pudo comprobar.
  - Se bloquea sola a los 5 minutos sin usarla (se puede cambiar) y al suspender la computadora, y antes
    guarda lo escrito. En Linux bloquea antes de suspender; en Windows y macOS, al volver.
  - Perfil con nombre, cédula, consultorio y zona horaria, que salen en los PDF y la agenda.
  - La base de datos cambia de versión sin perder nada: primero se copia. Los datos del primer prototipo no
    se convierten ni se borran.
- Monali Lite: pacientes y expedientes, con las reglas de Monali.
  - Alta y edición con todos sus datos; la CURP se revisa con su dígito verificador. Avisa si alguien podría
    estar repetido. Se busca por nombre, teléfono o CURP, sin importar los acentos.
  - Archivar guarda aparte y se deshace. El bloqueo por solicitud ARCO no: la persona, sus citas y todos sus
    expedientes dejan de verse, también los de pareja o familia.
  - Un expediente individual por paciente, y los de pareja o familia que hagan falta. Historia, diagnósticos,
    medicación, contactos de emergencia y siguiente sesión guardan cada versión; las anteriores se consultan
    y no se pueden cambiar ni borrar.
  - Diagnósticos con la CIE-11 de la OMS incluida y la CIE-10 importada de un CSV.
  - Salir de la ficha de un paciente con cambios sin guardar pide confirmarlo. Si la app se bloquea así, esos
    cambios se pierden, y lo dice.
- Monali Lite: notas con plantilla, firma y anexos.
  - Cada expediente guarda las notas que hagan falta, con las plantillas de Monali o con propias: textos con
    formato, texto corto, escala, sí o no, opciones, fecha y número. Cambiar una plantilla crea una versión, y
    las notas conservan la suya. Las del prototipo anterior quedan como borradores de la narrativa libre.
  - Lo que se escribe se guarda cada 3 segundos: una nota, una sección del expediente o un anexo no se pierden
    si el programa se cierra de golpe. Las secciones a medias no crean versiones por sí solas.
  - Firmar revisa los campos obligatorios, pide confirmarlo y no se deshace: la nota ya no se puede cambiar ni
    borrar, y se le agregan anexos con fecha. La lista dice si cada firma verifica, no verifica o no se pudo
    comprobar. Una nota firmada en Lite verifica en Monali, y al revés.
  - Las respuestas que la plantilla marca como alerta se ven en la lista de notas, en el expediente y en la
    ficha.
- Monali Lite: adjuntos y tareas.
  - Archivos PDF, JPEG y PNG de hasta 10 MB en el expediente, en una nota sin firmar o en el anexo que se está
    escribiendo. Se reconocen por su contenido, y se guardan cifrados y firmados dentro de la base, también en
    los respaldos.
  - Al firmar la nota o agregar el anexo, sus adjuntos ya no se pueden cambiar, quitar ni aumentar. La firma de
    la nota cubre los suyos, igual que en Monali. Los del expediente se archivan, y eso no se deshace.
  - Guardar una copia avisa que queda sin cifrar. Si el adjunto no corresponde a su firma, no se entrega.
  - Tareas con fecha límite, que se marcan como hechas o canceladas. Las vencidas se distinguen en la lista.
- Monali Lite: agenda con las reglas de Monali.
  - Vistas de día, semana y mes. Las citas se crean, se abren, se reagendan y se cancelan, también con puro
    teclado, y pasan por los mismos estados que en Monali. Al marcar una como atendida, su precio ya no cambia.
  - Tipos de cita con duración, precio, color, modalidad y la prueba que se aplica; consultorios con salas.
    Sus nombres se guardan cifrados.
  - Horario de la semana, descanso entre citas, días libres y horario extra. Los festivos oficiales de México
    no se agendan, salvo que se diga que se trabajan.
  - Series de 2 a 52 citas, cada semana, cada dos semanas o cada mes, que conservan la hora local aunque
    cambie el reloj. Si una fecha no se puede, no se agenda ninguna y dice cuáles fallan. Se pueden cancelar
    juntas las que faltan.
  - Si la sala está ocupada, hay otra cita, queda fuera del horario, no deja el descanso o la hora no existe
    ese día, dice cuál es el problema y no agenda. La base de datos impide aparte que dos citas se encimen.
  - Las citas que ya había se conservan todas, aunque dos se encimen, con un tipo «Sesión» sin precio.
- Monali Lite: pagos, recibos, gastos y finanzas con las cuentas de Monali.
  - Anticipos y pagos de cada cita, con su saldo. Uno equivocado se anula, no se borra, y su número de recibo
    no vuelve a usarse. El recibo sale en PDF con la misma plantilla que en Monali, también el de uno anulado.
  - Gastos por categoría, únicos o de cada mes, con fecha final si la tienen. El concepto se guarda cifrado.
  - Lo cobrado, lo pendiente de cobro, los gastos y la utilidad de las fechas que se elijan. Todo se cuenta en
    centavos enteros, y las pruebas comparan los totales con los que da el código de Monali.
- Monali Lite sabe leer y escribir lo mismo que Monali: firmas de notas y adjuntos, llave de recuperación,
  sobres del expediente (también los que contestó el paciente en un link), revisión de una nota contra su
  plantilla y paquetes `.monali`. Los paquetes todavía no se usan en la ventana. `make lite-muestras`
  regenera los sintéticos con los que cada programa comprueba que abre los del otro.
