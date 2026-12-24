# Monali en Unraid

Necesitas Unraid **6.12 o más nuevo** con Docker activado.

## Antes de empezar

1. Desde **Apps** instala el plugin **Docker Compose Manager**: agrega el comando
   `docker compose`. Revisa con `docker compose version` (2.24 o más nuevo).
2. Entra por SSH o abre la **Terminal** desde la barra superior.
3. Si `git` no está, baja el `.zip` del repositorio en otra computadora y cópialo a la carpeta
   compartida.

## Puertos 80 y 443

La interfaz de Unraid usa el 80 y el 443. Tienes dos opciones:

- Mover la interfaz a otros puertos en **Settings → Management Access**, o
- Dejarla y poner a Caddy en otros, en `.env`:

  ```sh
  CADDY_PUERTO_HTTP=8080
  CADDY_PUERTO_HTTPS=8443
  ```

  y en el router reenviar el **80 de internet al 8080** y el **443 al 8443**.

## Instalar Monali

Clona en `appdata`, que vive en el arreglo protegido:

```sh
cd /mnt/user/appdata
git clone https://github.com/andre-cl/Monali.git monali
```

y sigue [Instalar Monali con HTTPS](instalacion.md) desde el paso 1 (ya dentro de
`/mnt/user/appdata/monali`).

Los volúmenes de Docker (la base de datos y los adjuntos) viven donde Unraid guarda Docker, no
en `appdata`: un respaldo de `appdata` **no** los incluye. Configura los
[respaldos de Monali](respaldos.md).
