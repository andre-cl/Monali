# Monali en un VPS

Cualquier VPS **amd64 o arm64** con Debian o Ubuntu y 2 GB de RAM o más.

## Antes de empezar

- En tu proveedor de DNS crea un registro **A** (y **AAAA** si el VPS tiene IPv6) de tu dominio
  hacia la IP del VPS.
- Elige un centro de datos acorde a tus obligaciones legales sobre dónde viven los datos de
  tus pacientes.

## Instalar Docker

```sh
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER"   # cierra sesión y vuelve a entrar
docker compose version            # 2.24 o más nuevo
```

## Firewall

Deja abiertos solo SSH, 80 y 443. Con `ufw`:

```sh
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Ojo: los puertos que publica Docker no pasan por `ufw`. Por eso el puerto 8000 de Monali no se
publica en `deploy/docker-compose.caddy.yml`.

## Instalar Monali

Sigue [Instalar Monali con HTTPS](instalacion.md). En un VPS los puertos 80 y 443 suelen estar
libres, así que no necesitas `CADDY_PUERTO_*`.

Configura los [respaldos](respaldos.md) hacia **otro** lugar (S3 o SFTP): si el proveedor pierde
el VPS, pierde también lo que guardaste en él.
