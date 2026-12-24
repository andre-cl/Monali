# Canales de aviso

Monali puede avisar a tus pacientes por correo, Telegram, WhatsApp o con enlaces `wa.me` que tú
mandas con un clic. Ningún canal es obligatorio; sin ellos Monali funciona completo.

Se configuran en **Configuración → Canales de aviso** (solo admin). Los campos de cada canal
aparecen al marcar **Activo**. Las contraseñas y los tokens
se guardan cifrados y nunca se vuelven a mostrar. Si dejas el campo vacío al guardar, se conserva
el que ya estaba. Cada canal tiene **Enviar prueba** para comprobar que funciona.

## Avisos automáticos

Con un canal activo, Monali avisa al paciente cuando:

- recibe su solicitud de cita, y cuando la apruebas o no la puedes agendar;
- cancelas o reprogramas una cita, o cancelas una serie;
- faltan 24 horas para su cita confirmada (recordatorio);
- le asignas una tarea y activas **Enviar al paciente**. El aviso dice que hay una tarea, pero no
  cuál: el contenido solo lo puede leer el paciente con su consultorio.

Monali prueba los canales en este orden: Telegram, correo y WhatsApp, usando el primer dato de
contacto que el paciente tenga y el canal esté activo. Si ninguno aplica, el aviso queda como
*Sin canal activo*.

**Registro de avisos** (en la misma pantalla) muestra cada aviso con su fecha, canal y estado
(en cola, enviado, falló o sin canal activo). Nunca muestra el texto ni el destino.

## Correo (SMTP)

Usa el servidor de correo de tu dominio o de tu proveedor. Necesitas servidor, puerto, usuario,
contraseña, seguridad (`starttls` en el puerto 587, `ssl` en el 465) y remitente, por ejemplo
`Consultorio Pérez <avisos@consultorio.mx>`. Con Gmail u Outlook, la contraseña es una
*contraseña de aplicación*, no la de tu cuenta. `ninguna` (sin cifrar) solo se acepta con un
servidor de tu red local, como un relé en la misma máquina: por internet, la contraseña viajaría
en claro.

## Telegram

1. En Telegram, abre **@BotFather**, manda `/newbot` y sigue los pasos. Te da un token como
   `123456789:AAH…`.
2. En el canal Telegram marca **Activo**, pega el token y guarda. **Enviar prueba** confirma que el bot
   responde.
3. En la ficha de un paciente, **Invitar por Telegram** da un link. Mándaselo. Cuando lo abre y
   toca *Iniciar*, queda suscrito en menos de un minuto y el bot le confirma. La ficha muestra
   «Suscrito».

El link sirve una vez y caduca en 7 días. Para probar sin un paciente real, invita al paciente
de ejemplo del recorrido guiado y abre el link en tu teléfono.

Monali consulta a Telegram cada minuto. No necesita que tu servidor se vea desde internet.

## WhatsApp Cloud API

Es la API oficial de Meta. Cada instalación usa su propia cuenta y Meta cobra por mensaje.
Fuera de una conversación abierta, Meta solo deja enviar **plantillas aprobadas**.

1. En [developers.facebook.com](https://developers.facebook.com) crea una app de tipo
   *Business* y agrega el producto **WhatsApp**.
2. En *WhatsApp → Configuración de la API* Meta te da un **número de prueba gratuito**. Copia el
   *Phone number ID* y un token de acceso. Agrega hasta cinco teléfonos autorizados para recibir.
3. En el canal WhatsApp marca **Activo**, pégalos y guarda.
4. **Enviar prueba** a uno de los teléfonos autorizados manda la plantilla `hello_world`, que Meta
   trae aprobada.

El token temporal de Meta dura 24 horas. Para uso real crea un *usuario del sistema* con un
token permanente.

## Enlaces wa.me

Gratis y sin cuenta. Monali arma el mensaje y te da un link que abre WhatsApp con el texto
listo. Tú lo envías desde tu teléfono o WhatsApp Web. Solo actívalo.

## Teléfonos

Escribe el número nacional (`55 1234 5678`) y Monali agrega la lada del país (52 en México).
Si empieza con `+`, se usa tal cual (`+1 555 010 0199`).
