# Primeros pasos

## La primera vez: el asistente de bienvenida

La primera vez que abres Monali aparece **Bienvenida a Monali**. Lo hace quien administra.

1. **Token de instalación**: está en el log del contenedor la primera vez que arranca
   ([Instalar Monali](instalacion.md#3-primer-arranque)).
2. **Paso 1 de 2: tu instalación**.
    - **¿Quién va a usar Monali?** *Solo yo* o *Varias personas (clínica o equipo)*. Con varias
      personas podrás invitar a terapeutas y recepción, cada quien con su rol. Se puede cambiar
      después en *Configuración → Organización*.
    - **Cifrado de los expedientes** (no se cambia después):
        - **Estándar**: el servidor guarda una copia cifrada de la llave de la organización. Si
          alguien pierde su contraseña y su kit, un administrador puede devolverle el acceso.
        - **De extremo a extremo**: solo los navegadores de tu equipo tienen la llave; el
          servidor nunca puede leer las notas. Si pierdes tu contraseña y tu kit, **nadie** puede
          recuperar tus expedientes.
    - **País** y **Pedir segundo factor a todos (recomendado)**.
3. **Paso 2 de 2: tu cuenta de administración**: nombre, correo y contraseña.

## Tu contraseña

Monali pide una contraseña larga y te dice si es fácil de adivinar. Una frase de cuatro o cinco
palabras sin relación entre sí es fácil de recordar y difícil de adivinar.

Tu contraseña abre tus llaves **en el navegador**: por eso al entrar tarda unos segundos.

## Guarda tu llave de recuperación

Después de crear la cuenta aparece **Guarda tu llave de recuperación**. Es la única forma de
recuperar tus expedientes si olvidas la contraseña; nadie más la tiene, ni el administrador.

- Pulsa **Descargar como archivo** o **Imprimir** (copiarla no basta) y guárdala fuera de la
  computadora.
- Si olvidas la contraseña: en la pantalla de entrada, **Olvidé mi contraseña** → escribe tu
  correo y la llave. Eliges una contraseña nueva y recibes un kit nuevo; el anterior deja de
  servir.

## Segundo factor

Si tu organización lo pide, al entrar por primera vez verás **Activa tu segundo factor**:
escanea el código QR con una app de autenticación (Aegis, Google Authenticator o la de tu banco)
y escribe el código de 6 dígitos.

En *Configuración → Mi cuenta → Segundo factor* puedes además:

- **Agregar llave de acceso (passkey)**: la huella o el rostro de tu equipo.
- **Generar códigos de respaldo**: cada uno sirve una sola vez si pierdes tu celular. No se
  vuelven a mostrar.
- **Quitar** un factor: antes te pide confirmar con un factor que ya tengas.

Si pierdes el celular **y** los códigos de respaldo, pide a quien administra que reinicie tu
segundo factor ([Equipo y roles](equipo.md#si-alguien-pierde-su-segundo-factor)).

## Mi cuenta

En *Configuración → Mi cuenta* también están:

- **Datos profesionales**: nombre completo y cédula profesional (sale en el encabezado de los PDF).
- **Contraseña**: para cambiarla pide la actual. Al cambiarla se cierran tus demás sesiones; tu
  kit de recuperación sigue sirviendo.
- **Sesiones abiertas**: dónde tienes Monali abierto. **Cerrar** una o **Cerrar las demás
  sesiones** si no reconoces alguna.
- **Tu huella de firma**: compárala en persona con tus colegas. Si coincide con la que ven ellos,
  nadie se hizo pasar por ti.

## Cuando la sesión expira

Por seguridad, Monali cierra la sesión tras un rato sin uso y, aunque la uses, a las 12 horas del
login. Si solo expiró por inactividad, escribe tu contraseña en **Expiró tu sesión** y sigues
donde estabas.

## Preferencias

*Configuración → Preferencias* (se guardan solo en este navegador): orden al escribir fechas,
cómo se muestran, día de la semana, en qué día empieza la semana y formato de hora.

## Recorrido de bienvenida

La primera vez, Monali te ofrece un **Recorrido de bienvenida** de dos minutos. Crea un «Paciente
de ejemplo» con datos inventados para practicar y lo borra al terminar, junto con sus notas y
citas.
