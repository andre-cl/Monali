# Reservas en línea

Tus pacientes pueden pedir cita desde internet, sin cuenta, en tus horarios libres. Cada solicitud
espera a que la apruebes.

## Encender la página

Lo hace quien administra la organización:

1. En *Configuración → Tipos de cita*, marca *Reserva en línea* en los tipos de cita que quieres ofrecer. Los demás no
   aparecen en la página.
2. En *Configuración → Página de reservas*, escribe una dirección: de 3 a 40 minúsculas sin acentos, números y
   guiones, por ejemplo `mi-consultorio`. Pulsa *Guardar dirección*.
3. Comparte el link que aparece (`…/r/mi-consultorio`).

Para apagarla, pulsa *Apagar la página*. El link deja de funcionar al momento.

Si Monali está en tu red local, el paciente no podrá abrir el link desde su casa. Configura
`MONALI_URL_PUBLICA` (ver `instalacion.md`): el link usa esa dirección, y por ella solo se ven
las páginas para pacientes.

## Qué ve el paciente

Va por pasos, uno a la vez:

1. Elige el tipo de cita y el profesionista (si hay más de uno) y un día en el calendario del mes.
   Los días sin horarios libres salen en gris y no se pueden elegir.
2. Ve los horarios libres de ese día, cada media hora, y elige uno.
3. Escribe su nombre, apellidos, correo y teléfono.
4. Revisa el resumen y pulsa *Confirmar y pedir cita*.

*Cambiar horario*, en la página de su cita, usa el mismo calendario.

Un horario se ofrece si cabe en tu horario semanal o en un horario extra, no choca con un bloqueo,
con otra cita ni con otra solicitud pendiente, y respeta tu descanso entre citas. No ve quién
ocupa los demás horarios.

## Atender una solicitud

Las solicitudes aparecen en la agenda, junto al calendario. Al abrir una ves la fecha, el tipo y el
contacto. Elige:

* **El paciente.** Por omisión, *Paciente nuevo* con los datos que escribió. Si ya era tu paciente,
  Monali te propone a quienes coinciden por correo o apellidos.
* **La sala**, si la cita es presencial.

Pulsa *Aprobar y confirmar*: la cita queda confirmada en la agenda. Si mientras tanto alguien
agendó a esa hora, Monali te lo dice y la solicitud sigue pendiente.

*Rechazar* la descarta. En los dos casos, Monali borra el contacto de la solicitud: al aprobar ya
está en la ficha del paciente; al rechazar no se guarda.

Por ahora Monali no avisa al paciente: contáctalo tú para confirmarle (los avisos llegan en la
fase 10d). El panel muestra el **folio** de la solicitud, el mismo que tiene el paciente.

## El paciente y su cita: folio y código

Al pedir cita, el paciente recibe un **folio** (8 letras y números) y un **código** (6 dígitos).
Se le muestran una sola vez: Monali solo guarda una huella del código, de la que no se puede sacar el código.

Con ellos, en *¿Ya pediste cita?* (`…/r/mi-consultorio/cita`), el paciente:

* **Ve su cita**: pendiente, confirmada por ti, rechazada o cancelada.
* **Confirma que asistirá**, si ya la aprobaste. En la agenda, la cita dice «el paciente confirmó
  que asistirá».
* **La cancela o la cambia** a otro horario libre. Una solicitud pendiente, siempre; una cita
  aprobada, solo hasta las horas mínimas que elijas (ver abajo). Al cambiarla de horario conserva
  la sala, y su confirmación de asistencia se borra.

Si escribe mal el código 5 veces, el folio se bloquea y tiene que llamarte. Tú puedes seguir
atendiendo la cita desde la agenda.

## Reglas de la página

Con la página encendida, en *Configuración → Página de reservas → Reglas de la página*:

* **Horas mínimas para cancelar o cambiar en línea** (24 por omisión). Después, el paciente tiene
  que llamarte. 0 = siempre puede.
* **Dominios donde se puede incrustar la reserva**, uno por renglón (`https://mi-consultorio.mx`).
  Solo en esos sitios se puede mostrar tu página de reservas (ver abajo).
* **Reto anti-robots (ALTCHA)**. El navegador del paciente resuelve un cálculo de menos de un
  segundo al pedir cita, sin casillas ni imágenes y sin servicios de fuera. Enciéndelo si te
  llegan solicitudes falsas.

## En tu propio sitio

Agrega tu sitio a los **dominios donde se puede incrustar la reserva** (por ejemplo,
`https://mi-consultorio.mx`). Después copia el código que aparece en *Configuración → Página de
reservas*, debajo de tu link, y pégalo en tu página:

```html
<script src="https://tu-monali.mx/monali-booking.js" defer></script>
<monali-booking direccion="mi-consultorio"></monali-booking>
```

Tus pacientes piden cita, ven su folio y atienden su cita sin salir de tu sitio. Para usar tu
color, agrega `color="#2f6f4f"` al elemento. En un sitio que no autorizaste, el navegador no
muestra la reserva.

## Privacidad

El contacto se guarda cifrado. La bitácora registra cada solicitud, aprobación y rechazo, y cada vez
que el paciente ve, confirma, cancela o cambia su cita (también los códigos equivocados), sin el
contacto. Desde una misma conexión se aceptan hasta 10 solicitudes y 30 consultas con folio por
hora.

## Para desarrolladores: la API pública

La API de la página está documentada en `/api/public/v1/openapi.json` (y `/api/public/v1/docs`).
No usa cookies ni sesión; desde otro dominio solo responde a los dominios autorizados.
