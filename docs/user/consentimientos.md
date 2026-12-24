# Consentimientos

En la pestaña *Consentimientos* del expediente registras lo que el paciente acepta. Hay cuatro
tipos: tratamiento, aviso de privacidad, uso de IA y grabación de sesión. Un consentimiento firmado
ya no cambia. Si el paciente lo retira, se revoca y queda la fecha.

## Firmar en sesión

1. Pulsa *Firmar en sesión* y elige la plantilla.
2. El paciente lee el texto, ya con su nombre, el tuyo y tu cédula. La cédula se toma de tu perfil.
3. Escribe su nombre completo. Si quiere, traza su firma con el dedo, una pluma o el ratón.
4. Pulsa *Acepto y firmo*.

Monali guarda el texto exacto que vio, cifrado, y una huella (hash) de ese texto. Cuando abres el
consentimiento después, Monali revisa que el texto siga siendo el mismo que se firmó.

## Firmar por link

Si el paciente no está contigo, pulsa *Enviar link para firmar*. Elige la plantilla y en cuántos
días caduca, y pulsa *Crear link*. Copia el link y mándaselo por el medio que uses. El link se
muestra una sola vez.

El paciente lo abre en su teléfono o computadora, sin cuenta:

1. Escribe su nombre completo. El texto se llena con ese nombre, el tuyo y tu cédula.
2. Lee el texto y, si quiere, traza su firma.
3. Pulsa *Acepto y firmo*.

Lo que firma se cifra en su navegador antes de enviarse: ni siquiera el servidor puede leerlo.
Monali guarda también la fecha, la IP y el navegador desde los que firmó. El link sirve una sola
vez. Si ya se usó, caducó o lo revocaste, el paciente ve un aviso para que te pida uno nuevo.

Mientras nadie lo use, el link aparece en *Links pendientes* y puedes revocarlo. Para que el
paciente pueda abrirlo desde fuera de tu red, configura la dirección pública (la misma que usan
las pruebas por link). Si no quieres usar esta vía, apágala en *Configuración → Pruebas*, en
*Enviar link para firmar*.

## Firmado en papel

Pulsa *Registrar uno firmado en papel*. Elige el tipo, escribe el nombre de quien firmó y sube el
escaneo (PDF, JPEG o PNG). El escaneo se cifra como cualquier adjunto y aparece también en la
pestaña *Adjuntos*.

## Plantillas

Monali trae plantillas base para México (tratamiento y aviso de privacidad). Son un punto de
partida: revísalas con tu asesoría legal.

Para hacer la tuya, ve a *Plantillas*, elige *Consentimientos* y copia una incluida, o crea una
nueva. El texto es Markdown y puede usar `{{paciente}}`, `{{profesionista}}` y `{{cedula}}`. Cada
cambio crea una versión nueva, y cada consentimiento recuerda con cuál versión se firmó.

## Revocar

*Revocar* marca la fecha en que el paciente retiró su consentimiento. No se puede deshacer: si
vuelve a consentir, se firma uno nuevo.

Firmar, ver, revocar, y crear, abrir o revocar un link quedan en la bitácora. Lo que se registró antes en la vieja sección de
consentimientos se sigue viendo abajo, como «Registro anterior».
