# Monali en una Raspberry Pi

Funciona en una **Raspberry Pi 4 o 5** con un sistema de **64 bits** (la imagen es arm64; un
sistema de 32 bits no sirve). Recomendamos 4 GB de RAM o más.

## Antes de empezar

- Usa **Raspberry Pi OS (64-bit) Lite** o cualquier Debian/Ubuntu arm64. Revisa con
  `uname -m`: debe decir `aarch64`.
- Guarda los datos en un **SSD por USB**, no en la tarjeta microSD: una base de datos que escribe
  todo el día desgasta la tarjeta y una tarjeta dañada se lleva el expediente.
- Una fuente de poder oficial evita apagones a medio guardar.

## Instalar Docker

```sh
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER"   # cierra sesión y vuelve a entrar
docker compose version            # 2.24 o más nuevo
```

## Instalar Monali

Sigue [Instalar Monali con HTTPS](instalacion.md). La imagen publicada ya trae arm64 y solo se
descarga. Si la construyes en la Pi (o aún no hay imagen publicada), la primera vez es lenta
porque compila el frontend: déjala terminar.

Si la Pi está en casa, reenvía en el router los puertos 80 y 443 hacia su IP, y dale a la Pi una
IP fija (reserva DHCP en el router). Si tu proveedor cambia tu IP pública, usa un DNS dinámico.

Sin dominio público, mira [Solo en tu red local](instalacion.md#solo-en-tu-red-local).
