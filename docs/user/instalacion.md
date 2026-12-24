# Instalar Monali con HTTPS

Esta guía vale para cualquier equipo con Docker. Lo propio de cada uno está en su guía:
[Raspberry Pi](raspberry-pi.md) · [Unraid](unraid.md) · [TrueNAS](truenas.md) ·
[Synology](synology.md) · [VPS](vps.md).

Monali corre en un contenedor y **Caddy** va delante: pide y renueva solo el certificado
HTTPS y le pasa las peticiones a Monali. Las dos piezas vienen listas en `deploy/`.

## Qué necesitas

| Qué | Para qué |
| --- | --- |
| Un equipo **amd64 o arm64** (64 bits) con Docker y Docker Compose **2.24 o más nuevo** | Correr Monali. Revisa la versión con `docker compose version` |
| Un **dominio** (o subdominio) que apunte a la IP pública del equipo | Que Caddy obtenga el certificado. Sin dominio, ve [Solo en tu red local](#solo-en-tu-red-local) |
| Los puertos **80 y 443** de internet llegando al equipo | Let's Encrypt comprueba el dominio por ahí. En casa, se reenvían en el router |
| `git` | Bajar el código. Sin `git`, descarga el `.zip` del repositorio y descomprímelo |

La imagen de Monali se **descarga ya construida y firmada** de `ghcr.io/andre-cl/monali` (amd64 y
arm64); puedes [verificar la firma](#verificar-la-firma). Si no se puede descargar (antes de la
v1.0 todavía no hay imagen publicada) o prefieres [construirla tú](#construir-la-imagen-en-tu-equipo),
Docker la construye en tu equipo a partir del código: la primera vez tarda varios minutos (más
en una Raspberry Pi).

## 1. Bajar el código y configurar

```sh
git clone https://github.com/andre-cl/Monali.git monali
cd monali
cp .env.example .env
```

Todo lo que definas en `.env` llega a Monali. Si un compose fija esa misma variable (como
`MONALI_HTTPS` con Caddy), gana el compose. Cada vez que edites `.env`, aplica los cambios con
`docker compose up -d`.

Abre `.env` y define tu dominio, **sin** `https://`:

```sh
MONALI_DOMINIO=monali.ejemplo.mx
```

No hace falta tocar `MONALI_HTTPS`, `MONALI_ALLOWED_HOSTS`, `MONALI_CSRF_TRUSTED_ORIGINS` ni
`MONALI_PROXIES_CONFIABLES`: `deploy/docker-compose.caddy.yml` los llena a partir del dominio.

Si los puertos 80 o 443 del equipo ya están ocupados (pasa en casi todos los NAS), elige otros y
reenvía en el router el 80 y el 443 de internet hacia ellos:

```sh
CADDY_PUERTO_HTTP=8080
CADDY_PUERTO_HTTPS=8443
```

## 2. Arrancar

```sh
docker compose -f docker-compose.yml -f deploy/docker-compose.caddy.yml up -d --pull always
```

Con PostgreSQL en lugar de SQLite, define también `POSTGRES_PASSWORD` en `.env` y agrega el
tercer archivo:

```sh
docker compose -f docker-compose.yml -f docker-compose.postgres.yml -f deploy/docker-compose.caddy.yml up -d --pull always
```

Para no repetir los `-f` en cada comando, agrega a `.env` (separados por `:`):

```sh
COMPOSE_FILE=docker-compose.yml:deploy/docker-compose.caddy.yml
```

El resto de esta guía y las de [respaldos](respaldos.md) asumen que lo hiciste y escriben solo
`docker compose …`.

## 3. Primer arranque

El contenedor imprime un **token de un solo uso** en su log:

```sh
docker compose logs monali | grep token
# Monali aún no está configurado. Abre /bienvenida y usa este token: 4260…
```

Abre `https://tu-dominio/bienvenida`, pega el token y sigue el asistente: organización,
modo, cifrado, país y tu cuenta de administrador. Al final te pide **imprimir o descargar tu kit
de recuperación**: guárdalo fuera de la computadora.

¿Vienes de otra instalación? En la bienvenida elige **Restaurar un respaldo**. Antes del primer
arranque necesitas la llave maestra original: los pasos están en
[Restaurar en una instalación nueva](respaldos.md#restaurar-en-una-instalación-nueva).

## 4. Guarda la llave maestra

En el primer arranque el contenedor genera una **llave maestra** en el volumen. No va dentro de
los respaldos a propósito. Cópiala hoy a un lugar distinto del equipo (tu gestor de
contraseñas o una memoria USB guardada bajo llave):

```sh
docker compose exec monali cat /data/master_key
```

Luego configura los [respaldos](respaldos.md). Sin ellos, si el disco falla, se pierde todo.

## Actualizar

```sh
git pull
docker compose up -d --pull always
```

Las migraciones de la base de datos corren solas al arrancar. Cada cambio se prueba
actualizando desde todas las versiones anteriores, en SQLite y PostgreSQL (`make upgrade-test`),
así que puedes saltar de una versión vieja a la última sin pasar por las intermedias. La imagen `:1` sigue la última
versión 1.x; para quedarte en una versión exacta, pon en `.env` por ejemplo
`MONALI_IMAGE=ghcr.io/andre-cl/monali:1.2.3`.

## Verificar la firma

Cada imagen publicada está firmada con [cosign](https://docs.sigstore.dev/) por el workflow de
GitHub que la construyó, y trae su lista de componentes (SBOM, en formato SPDX) firmada junto a
ella. Con `cosign` instalado:

```sh
cosign verify ghcr.io/andre-cl/monali:1 \
  --certificate-identity-regexp '^https://github.com/andre-cl/Monali/\.github/workflows/release\.yml@refs/tags/v' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Si la firma no es de ese workflow, `cosign` termina con error: no uses esa imagen. Para revisar
el SBOM, cambia `verify` por `verify-attestation --type spdxjson` (mismas opciones); también
viene adjunto como `monali.spdx.json` en cada versión de GitHub.

## Construir la imagen en tu equipo

Si prefieres no usar la imagen publicada, construye la tuya a partir del código que bajaste:

```sh
docker compose up -d --build
```

Al actualizar, usa también `--build` en lugar de `--pull always`.

## Solo en tu red local

Sin dominio público, Caddy puede usar su propia autoridad de certificados. En
`deploy/Caddyfile` descomenta la línea `tls internal` y pon en `MONALI_DOMINIO` el nombre con
el que abres el equipo en tu red (por ejemplo `monali.local` o su IP). La primera vez, cada
navegador avisa que no conoce el certificado.

## Enviar pruebas a casa del paciente

Los links de pruebas (`docs/user/pruebas.md`) y consentimientos, y la página de reservas
(`docs/user/reservas.md`), deben abrir desde la casa del paciente. Si
Monali solo está en tu red local, define una dirección pública **solo para el paciente**:

```sh
# .env
MONALI_URL_PUBLICA=https://pruebas.tuconsultorio.mx
```

Con esa variable:

- Los links se arman con esa dirección aunque tú entres por la IP local.
- Por esa dirección Monali **solo** responde las páginas del paciente (`/p/…`, `/c/…`, `/r/…`,
  `/api/p/…`, `/api/c/…`, `/api/public/v1/…`, `/api/auth/csrf`, `/assets/…`). El inicio de sesión, el expediente y la API dan 404, así que
  publicarla no expone el resto de Monali.
- No hace falta repetirla en `MONALI_ALLOWED_HOSTS` ni en `MONALI_CSRF_TRUSTED_ORIGINS`.

Cómo hacer que esa dirección llegue a tu equipo, de lo más simple a lo más manual:

- **Un túnel, sin abrir puertos del router**: Cloudflare Tunnel o Tailscale Funnel apuntando a
  `http://<equipo>:8000` (o a Caddy). Sigue la guía del servicio que elijas.
- **Un dominio con Caddy**: reenvía el 80 y el 443 a este equipo y descomenta el bloque
  «Dirección pública para el paciente» de `deploy/Caddyfile`. Ese bloque también filtra las
  rutas, una segunda barrera además de la de Monali.

Si no configuras nada, Monali avisa al crear el link que solo abrirá dentro de tu red. En ese
caso, aplica la prueba en sesión.

## IA local en modo de extremo a extremo

En E2E el servidor no ve el expediente, así que el navegador enmascara el texto. Para que además
lo mande **directo** a una IA en tu red (Ollama, sin llave), autoriza su origen en los dos lados:

```sh
# .env de Monali
MONALI_IA_NAVEGADOR=http://192.168.1.20:11434
# en el equipo de Ollama
OLLAMA_ORIGINS=https://monali.tuconsultorio.mx
```

Sin esa variable, el texto enmascarado pasa por el servidor y el terapeuta lo acepta cada vez.

La **transcripción de sesiones** sigue la misma regla: en E2E el audio solo sale del navegador,
así que el servicio de transcripción (whisper.cpp o faster-whisper, sin llave) también va en
`MONALI_IA_NAVEGADOR` y debe aceptar el origen de Monali (CORS). En modo estándar el audio pasa
por el servidor solo en memoria; su tamaño máximo es `MONALI_TRANSCRIPCION_MAX_MB` (25 por
defecto). Una sesión larga en CPU puede tardar más que `MONALI_WEB_TIMEOUT` (300 s): usa GPU o
súbelo.

## Por qué así

- **El puerto 8000 deja de estar abierto.** Solo Caddy habla con Monali. Si alguien entrara
  directo podría inventar su IP en la bitácora.
- **Monali sabe la IP real del cliente.** Caddy la manda en el encabezado `X-Forwarded-For`, y
  Monali solo le cree a la IP fija de Caddy (`MONALI_PROXIES_CONFIABLES=172.30.80.10`). Esa IP
  sale en la bitácora y sirve para el bloqueo por intentos fallidos. Con la variable puesta,
  también `X-Forwarded-Proto` (si la conexión llegó por HTTPS) solo se le cree a Caddy. Si usas
  otro proxy (Traefik, nginx), pon su IP o su red en esa variable.
- **La red de Docker es `172.30.80.0/24`.** Si choca con tu red local, cámbiala en
  `deploy/docker-compose.caddy.yml` junto con las dos IPs que dependen de ella.

## Si algo falla

| Síntoma | Revisa |
| --- | --- |
| `docker compose` dice `unknown tag !reset` | Tu Docker Compose es anterior a 2.24: actualízalo |
| `define MONALI_DOMINIO en .env` | Falta `MONALI_DOMINIO` en `.env`, o no estás en la carpeta `monali` |
| El navegador no abre el dominio | El DNS apunta a otra IP, o el router no reenvía el 80 y el 443 |
| Caddy no obtiene certificado | `docker compose logs caddy`; casi siempre es el reenvío del puerto 80 |
| `Monali no puede arrancar; revisa estas variables` | El mensaje dice cuál falta o no es válida |
