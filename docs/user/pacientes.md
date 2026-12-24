# Pacientes y expedientes

En Monali el **paciente** es la ficha de identificación y contacto, y el **expediente** es su
historia clínica. Un paciente puede tener más de un expediente (por ejemplo, si regresa años
después por otro motivo), y un expediente puede ser de pareja o familia.

## Buscar y dar de alta

En **Pacientes** busca por nombre, teléfono o CURP. La lista va de 50 en 50; **Mostrar más**
trae los siguientes. **Ver archivados** muestra los archivados.

Para dar de alta: **Nuevo paciente**, llena los datos y pulsa **Dar de alta**. Solo nombres y
apellidos son obligatorios. La CURP se valida (dígito verificador incluido). **Enlace fijo (https)** sirve
si atiendes en línea siempre por la misma liga.

Si ya hay alguien con la misma CURP, o con el mismo nombre y una fecha de nacimiento que no
contradice (igual o sin capturar), Monali avisa antes de crear la ficha. El aviso trae un enlace a
cada coincidencia, incluso si está archivada. Si de verdad es otra persona, pulsa **Crear de todos modos**.
Si te equivocaste en algún dato, pulsa **Corregir datos**.

La ficha se guarda cifrada en la base de datos con la llave del servidor, para que la agenda, la
búsqueda y los avisos puedan usarla. Lo clínico (notas, secciones, adjuntos) va aparte y se cifra
en tu navegador.

## La ficha del paciente

- **Editar datos**.
- **Agendar cita**.
- **Invitar por Telegram**: crea un link para que el paciente reciba avisos
  ([Canales de aviso](avisos.md)). Sirve una vez y caduca en 7 días.
- **Expedientes**: **Abrir expediente** la primera vez; **Abrir otro expediente** solo si empieza
  un proceso distinto (el nuevo empieza vacío y no se mezcla con el anterior).
- **Expediente de pareja o familia**: un solo expediente para este paciente y las personas que
  elijas. Cada una conserva su ficha y ve el expediente en ella.
- **Archivar** (pide confirmación): no borra nada; el expediente se conserva (NOM-004) y puedes **Volver a activos**.
- **Bloquear por solicitud ARCO** (solo administración): si la persona pidió cancelar sus datos,
  el paciente y sus expedientes dejan de verse para todos, incluso administradores. Se conservan
  solo el plazo legal. **No se puede deshacer.**

## El expediente

Cada expediente tiene pestañas:

| Pestaña | Qué guarda |
| --- | --- |
| **Notas** | Las notas de sesión ([Notas de sesión](notas.md)) |
| **Pruebas** | Las pruebas aplicadas y su evolución ([Pruebas psicológicas](pruebas.md)) |
| **Historia clínica**, **Medicación**, **Contactos de emergencia**, **Para la siguiente sesión** | Texto libre con versiones: **Editar** y **Guardar versión nueva**; las anteriores quedan en **Versiones anteriores** |
| **Diagnósticos** | Búsqueda en el catálogo CIE |
| **Consentimientos** | [Consentimientos](consentimientos.md) |
| **Tareas** | Tareas con fecha límite; las vencidas salen en [Inicio](inicio.md) |
| **Adjuntos** | [Adjuntos](adjuntos.md) |
| **IA** | Resúmenes y preguntas, si está activa ([Inteligencia artificial](ia.md)) |

Si dos personas editan la misma sección a la vez, la segunda ve «Alguien guardó una versión más
nueva mientras escribías»: Monali carga la nueva para que revises y vuelvas a guardar.

Para el PDF del expediente o de su resumen, ve [PDF de notas y expedientes](pdf.md).

## Compartir un expediente

En **Acceso**, el responsable del expediente (o un administrador) lo comparte con un colega:
**Compartir con** → **Compartir**. Sirve para interconsulta, supervisión o coterapia. Quien lo
recibe lo ve en **Casos compartidos**.

En modo de un solo profesionista no hay con quién compartir: **Acceso**, **Casos compartidos** y
la casilla **Compartidos conmigo** no aparecen. El **expediente de pareja o familia** sí, porque se
comparte entre pacientes, no entre profesionistas.

**Quitar acceso** corta el acceso de inmediato. Como esa persona ya tuvo la llave, Monali pide
**Crear llave nueva** antes de volver a escribir: la llave nueva solo la tendrás tú (y la copia
de la clínica, si aplica); vuelve a compartir con quien siga atendiendo.
