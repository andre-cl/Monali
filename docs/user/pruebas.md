# Pruebas psicológicas

Monali trae el PHQ-9 (depresión), el GAD-7 (ansiedad) y la PCL-5 (estrés postraumático), en
su versión oficial en español. Por qué solo esas: [revisión de licencias](pruebas-licencias.md).

## Aplicar una prueba: se agenda como cita

Aplicar una prueba es una cita más. La pestaña **Pruebas** del expediente solo muestra lo ya
aplicado.

1. Quien administra crea, una sola vez, un **tipo de cita que aplica la prueba**:
   Configuración → **Tipos de cita** → *Prueba que se aplica* (por ejemplo, «Aplicación PHQ-9»).
   La prueba de un tipo se puede cambiar o quitar después, en la tabla de tipos.
2. Agenda una cita de ese tipo como cualquier otra.
3. El día de la cita, en **Inicio**, la cita trae su propio botón en lugar de *Escribir nota*:
   - **Con sala (presencial): Subir prueba.** Sube el archivo escaneado de la prueba en papel
     (PDF, JPG o PNG; se cifra en tu navegador). Puedes **guardar solo el archivo** o
     **capturar también las respuestas**: con ellas Monali califica y la prueba entra en la
     gráfica.
   - **Sin sala (en línea): Aplicar prueba.** Elige *Enviar link al paciente* (ver abajo) o
     *Aplicarla ahora*, si la contestan juntos en la videollamada.
   - **Ya aplicada: Ver resultado.**

Al aplicarla ahora, marca una respuesta por reactivo y pulsa **Guardar resultado**. Si falta
alguno, Monali te lleva a él. Las preguntas de texto libre y de casillas son opcionales. Si la
prueba pide un aviso (la PCL-5), aparece arriba.

La calificación la hace tu navegador. El resultado se cifra con la llave del expediente antes
de salir: el servidor no ve respuestas ni puntajes, solo sabe que hay una alerta. El resultado
queda ligado a su cita, y la cita se marca como **completada** (si no estaba cancelada).

Un resultado guardado **no se cambia ni se borra**. Si te equivocaste, aplica la prueba otra vez;
quedan los dos.

## Mandar una prueba por link (aplicación remota)

Para que el paciente la conteste desde su casa, sin cuenta:

1. Desde la cita en **Inicio** (*Aplicar prueba* → *Enviar link al paciente*), elige en cuántos
   días caduca el link (1 a 30; 7 si no cambias nada) y pulsa **Enviar link**.
2. **Copia el link en ese momento**: Monali no lo vuelve a mostrar. Mándalo por el medio que
   uses con tu paciente.
3. El paciente lo abre, ve el aviso de la prueba si lo trae, contesta y pulsa **Guardar
   resultado**. El resultado aparece en tu historial marcado como *remota*.

Si Monali está solo en tu red local, al crear el link aparece un aviso: el paciente no lo podrá
abrir desde su casa. Quien administra Monali lo resuelve con `MONALI_URL_PUBLICA`
(`docs/user/instalacion.md`, «Enviar pruebas a casa del paciente»); mientras, aplica la prueba
en sesión.

Cada link sirve **una sola vez**. Si ya se usó, caducó o lo revocaste, el paciente ve un
mensaje amable que le pide uno nuevo. Mientras nadie lo conteste aparece en *Links sin
contestar*, con el botón **Revocar**.

Las respuestas se cifran en el navegador del paciente y solo las puede abrir quien tenga
acceso al expediente; el servidor no las ve, ni en modo E2E. Si alguien pierde el acceso al
expediente, los links pendientes dejan de servir y hay que mandarlos de nuevo.

Ten en cuenta que, en una prueba remota, **la marca de alerta del tablero la manda el
navegador del paciente**. Las alertas que ves al abrir el resultado sí las calcula Monali con
sus respuestas. Revisa los resultados remotos aunque no tengan alerta.

## Alertas

Algunas respuestas piden atención inmediata; por ejemplo, en el PHQ-9 cualquier respuesta
distinta de «Ningún día» en el reactivo 9. El resultado se marca con **Alerta: reactivo 9**.

La alerta sigue mientras el resultado más reciente **de esa prueba** la traiga. Aplicar otra
prueba (un GAD-7, por ejemplo) no la apaga.

## Historial y gráfica

Debajo, cada prueba aplicada tiene su historial y una gráfica de evolución. Las bandas de
fondo son los puntos de corte (mínima, leve, moderada…); la tabla bajo la gráfica tiene los
mismos datos para quien usa lector de pantalla o prefiere leer números.

## Crear tus propias pruebas

En Configuración → **Pruebas** está la lista de pruebas: las *incluidas* (vienen con Monali) y
las *propias*. Pulsa **Nueva prueba** para armar una como un formulario:

- Cada pregunta puede ser de **opción única** (con valor numérico, la única que suma puntos),
  **casillas** (varias respuestas, sin puntaje) o **texto libre** (sin puntaje).
- **Puntajes** (opcional): suman las preguntas de opción que elijas. Cada puntaje puede tener
  rangos de **interpretación**, sin huecos del mínimo al máximo.
- **Alertas** (opcional): marcan el resultado cuando una respuesta llega a un valor.

A la derecha ves la prueba como la verá quien la conteste. Cada vez que guardas se crea una
versión nueva: los resultados viejos se siguen leyendo con la versión con la que se aplicaron.
Una prueba incluida no se edita, pero puedes **duplicarla** para hacer la tuya. Archivar una
prueba la quita de la lista y de los tipos de cita; sus resultados se siguen viendo.

Si la prueba tiene derechos de autor, usarla es responsabilidad de quien la crea.

## Apagar pruebas

- **Para toda la organización** (administrador): Configuración → **Pruebas**.
- **Solo para ti**: Configuración → **Preferencias** → *Pruebas que uso*.

Una prueba apagada no se ofrece ni se puede aplicar. Sus resultados anteriores se siguen viendo.
La casilla *Aplicación remota* apaga el envío de pruebas por link; los links ya enviados dejan
de servir.

## Quién puede qué

| Rol | Ver resultados | Aplicar y mandar links | Crear pruebas propias |
|---|---|---|---|
| Administrador | Sí | Sí | Sí |
| Terapeuta | Sí | Sí | Sí |
| Supervisor | Sí | No | No (solo las ve) |
| Recepcionista y auditor | No | No | No |

Crear tipos de cita (y decidir cuál aplica una prueba) es solo del administrador.

Además del rol, hace falta tener acceso al expediente.
