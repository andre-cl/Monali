# Monali en un Synology

Necesitas un modelo **amd64 o arm64** con **DSM 7.2 o más nuevo** y el paquete
**Container Manager**. Los modelos con procesador ARM de 32 bits no sirven.

## Antes de empezar

1. Instala **Container Manager** desde el Centro de paquetes.
2. Activa SSH en **Panel de control → Terminal y SNMP** y entra con un usuario administrador.
3. Revisa la versión de Compose: `sudo docker compose version` (2.24 o más nuevo). Si es más
   vieja, actualiza Container Manager.
4. Para tener `git`, instala el paquete **Git Server**. Si no quieres instalarlo, baja el `.zip`
   del repositorio en otra computadora y súbelo con File Station.

En DSM, los comandos de Docker necesitan `sudo`.

## Puertos 80 y 443

DSM ya usa el 80 y el 443. Deja los de DSM como están y pon a Caddy en otros, en `.env`:

```sh
CADDY_PUERTO_HTTP=8080
CADDY_PUERTO_HTTPS=8443
```

En el router reenvía el **80 de internet al 8080** del NAS y el **443 al 8443**.

## Instalar Monali

Clona en una carpeta compartida, por ejemplo `/volume1/docker/monali`, y sigue
[Instalar Monali con HTTPS](instalacion.md) anteponiendo `sudo` a cada `docker compose`.

Para actualizar, entra otra vez por SSH (`git pull` y `sudo docker compose up -d --pull always`).
