# Respaldos

Monali respalda **toda la instalación** (base de datos y adjuntos) en un solo archivo
`.monali-respaldo`, cifrado. Se hace solo una vez al día y también desde
**Configuración → Respaldos → Respaldar ahora**.

## Tres cosas que debes guardar

| Qué | Dónde está | Sin ella… |
| --- | --- | --- |
| Los archivos `.monali-respaldo` | En el destino que configures (abajo) | No hay nada que restaurar |
| La **frase de respaldo** | Solo en tu cabeza o en tu gestor de contraseñas: el servidor no la guarda | Los respaldos no se pueden abrir |
| La **llave maestra** del servidor | El archivo `/data/master_key` del volumen (o `MONALI_MASTER_KEY`) | Los secretos de inicio de sesión y, en modo estándar, la llave de la organización no se pueden abrir |

La llave maestra **no va dentro del respaldo** a propósito: si fuera junto, el respaldo solo lo
protegería la frase. Cópiala una vez a un lugar distinto del destino de respaldos, por ejemplo
una memoria USB guardada bajo llave o tu gestor de contraseñas:

```sh
docker compose exec monali cat /data/master_key
```

## Configurar el destino

Con variables de entorno en `.env` (luego aplica con `docker compose up -d`):

```sh
# Una carpeta (idealmente otro disco montado en el contenedor):
MONALI_RESPALDO_DESTINO=file:///respaldos

# S3 o compatible (Backblaze B2, MinIO, Wasabi…):
MONALI_RESPALDO_DESTINO=s3://mi-cubeta/monali/
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_DEFAULT_REGION=us-east-1
MONALI_RESPALDO_S3_ENDPOINT=https://s3.us-west-004.backblazeb2.com   # solo si no es AWS

# SFTP (un NAS, otro servidor):
MONALI_RESPALDO_DESTINO=sftp://usuario@nas.local:22/respaldos/monali
MONALI_RESPALDO_SFTP_KEY_FILE=/data/sftp_key            # llave privada SSH
MONALI_RESPALDO_SFTP_KNOWN_HOSTS=/data/known_hosts      # obligatorio
```

Para SFTP, Monali solo se conecta a un servidor cuya huella conoce. Créala una vez desde una
computadora de confianza y revisa que la huella sea la de tu NAS:

```sh
ssh-keyscan -p 22 nas.local > known_hosts
```

`MONALI_RESPALDO_CONSERVAR` (14 por omisión) dice cuántos respaldos guardar; los más viejos se
borran después de cada respaldo exitoso.

Luego entra a **Configuración → Respaldos** y escribe la frase (mínimo 12 caracteres). Si la
cambias, los respaldos anteriores se siguen abriendo con la frase anterior.

## Restaurar en una instalación nueva

Solo se restaura en una instalación **sin datos**: nunca encima de una que ya se usa.

1. Instala Monali en el equipo nuevo con el **mismo** `MONALI_RESPALDO_DESTINO` y la **misma
   llave maestra** (copia tu `master_key` al volumen nuevo, o pon `MONALI_MASTER_KEY`, antes del
   primer arranque).
2. Abre Monali. En la bienvenida elige **Restaurar un respaldo**, pega el token del log del
   contenedor, elige el respaldo y escribe la frase.
3. Inicia sesión con tu correo y contraseña de siempre.

Desde la consola (útil para respaldos grandes):

```sh
docker compose exec monali python manage.py monali_restaurar --listar
docker compose exec -it monali python manage.py monali_restaurar monali-20261122-030000-000000.monali-respaldo
```

Si la llave maestra no es la correcta, Monali no arranca y lo dice: restaura la original; no
generes otra. Cada respaldo va firmado con una llave que sale de la llave maestra, así que
tampoco se restaura uno que no haya creado tu instalación. Los respaldos de Monali 0.7 o
anteriores no llevan firma y ya no se aceptan: después de actualizar, crea uno nuevo.
