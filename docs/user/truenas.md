# Monali en TrueNAS

Necesitas **TrueNAS Community Edition (antes SCALE) 24.10 o más nuevo**, que usa Docker. TrueNAS
CORE no sirve porque no tiene Docker.

## Antes de empezar

1. En **Apps** elige un pool para las aplicaciones: así se activa Docker.
2. Crea un dataset para el código, por ejemplo `tanque/monali`.
3. Activa SSH en **System → Services** y entra con un usuario administrador. Revisa con
   `sudo docker compose version` (2.24 o más nuevo).

En TrueNAS, los comandos de Docker necesitan `sudo`.

## Puertos 80 y 443

La interfaz de TrueNAS usa el 80 y el 443. Muévela a otros puertos en
**System → General Settings → GUI**, o deja la interfaz y pon a Caddy en otros, en `.env`:

```sh
CADDY_PUERTO_HTTP=8080
CADDY_PUERTO_HTTPS=8443
```

y en el router reenvía el **80 de internet al 8080** y el **443 al 8443**.

## Instalar Monali

```sh
cd /mnt/tanque/monali
sudo git clone https://github.com/andre-cl/Monali.git .
```

y sigue [Instalar Monali con HTTPS](instalacion.md) desde `cp .env.example .env`, anteponiendo
`sudo` a cada comando.

Monali queda fuera del catálogo de **Apps**: no aparece ahí ni se actualiza desde la interfaz.
Actualízalo por SSH (`git pull` y `up -d --pull always`).
