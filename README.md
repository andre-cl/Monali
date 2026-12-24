# Monali

Expediente clínico electrónico **open source y self-hosted** para psicoterapeutas,
pensado primero para México. Corre en una Raspberry Pi, un homelab, un NAS o un VPS, y
funciona sin internet dentro de tu red.

> Estado: **en beta**, camino a la v1.0. Todavía no hay imagen publicada: Docker la construye en
> tu equipo la primera vez.
> Los cambios de cada versión, en [`CHANGELOG.md`](CHANGELOG.md).

## Qué hace hoy

- **Pacientes y expediente:** ficha de identificación, historia clínica, diagnósticos CIE,
  consentimientos, tareas y adjuntos. Búsqueda, archivo y bloqueo por derechos ARCO.
- **Notas clínicas** con plantillas YAML (SOAP, DAP, BIRP, narrativa, o las tuyas en el editor),
  autoguardado, **firma Ed25519 inmutable** y anexos fechados.
- **Agenda** de día y semana: tipos de cita, series recurrentes, consultorios y salas sin
  choques, horario y días libres, y enlace iCal privado (solo iniciales).
- **Mi día:** citas de hoy, alertas, borradores y tareas vencidas.
- **Organización** en modo de un solo profesionista o de varios, con roles (administrador,
  terapeuta, recepcionista, supervisor, auditor) e invitaciones.
- **Cifrado en dos capas** con libsodium. En modo E2E el servidor nunca ve las notas en claro.
  Kit de recuperación, segundo factor (app, códigos o passkey) y bloqueo por inactividad.
- **Bitácora de auditoría** encadenada con HMAC: toda acción sobre datos de pacientes queda
  registrada.
- **PDF** de notas, expediente y resumen, generados en el navegador
  ([`docs/user/pdf.md`](docs/user/pdf.md)).
- **Respaldos cifrados** a carpeta, S3 o SFTP, uno al día con retención de 14
  ([`docs/user/respaldos.md`](docs/user/respaldos.md)).

## Instalar (uso real, con HTTPS)

El manual completo (uso diario y administración) está en [`docs/user/`](docs/user/index.md);
`make docs-serve` lo muestra como sitio.

Necesitas un equipo amd64 o arm64 con Docker y Docker Compose 2.24+, y un dominio que apunte a
él. La guía completa es [`docs/user/instalacion.md`](docs/user/instalacion.md); hay una por
plataforma: [Raspberry Pi](docs/user/raspberry-pi.md) · [Unraid](docs/user/unraid.md) ·
[TrueNAS](docs/user/truenas.md) · [Synology](docs/user/synology.md) · [VPS](docs/user/vps.md).

En resumen:

```bash
git clone https://github.com/andre-cl/Monali.git monali && cd monali
cp .env.example .env          # define MONALI_DOMINIO=monali.ejemplo.mx
docker compose -f docker-compose.yml -f deploy/docker-compose.caddy.yml up -d --pull always
```

Caddy va delante y obtiene el certificado HTTPS solo. Para PostgreSQL en lugar de SQLite,
define `POSTGRES_PASSWORD` en `.env` y agrega `-f docker-compose.postgres.yml`. Todas las
variables están explicadas en [`.env.example`](.env.example); si falta alguna obligatoria,
Monali no arranca y te dice cuál.

### Primer arranque

1. Busca el token de un solo uso en el log:
   `docker compose logs monali | grep token`
2. Abre `https://tu-dominio/bienvenida`, pega el token y sigue el asistente: organización,
   modo, cifrado, país y tu cuenta de administrador.
3. **Imprime o descarga tu kit de recuperación** y guárdalo fuera de la computadora.
4. **Copia la llave maestra** a un lugar distinto del equipo (no va dentro de los respaldos):
   `docker compose exec monali cat /data/master_key`
5. Configura los [respaldos](docs/user/respaldos.md). Sin ellos, si el disco falla, se pierde todo.

¿Vienes de otra instalación? En la bienvenida elige **Restaurar un respaldo**
([pasos](docs/user/respaldos.md#restaurar-en-una-instalación-nueva)).

### Actualizar

```bash
git pull
docker compose up -d --pull always   # las migraciones corren solas al arrancar
```

## Probarlo en tu computadora

Sin dominio ni HTTPS, solo en `localhost`:

```bash
make up                                   # o: docker compose up -d --build
curl http://localhost:8000/health         # {"status": "ok", "database": "ok"}
docker compose logs monali | grep token   # y abre http://localhost:8000/bienvenida
make down                                 # detiene; los datos quedan en el volumen
```

## Desarrollo

Necesitas [uv](https://docs.astral.sh/uv/), Node 24+ y Docker (y el cliente de PostgreSQL 16+
para `make test-pg`).

```bash
make install   # dependencias + ganchos de pre-commit
make dev       # backend :8000 + frontend :5173 con recarga automática
```

Primer arranque en desarrollo y datos sintéticos (nunca datos reales):

```bash
cd backend
uv run python manage.py monali_init --token     # token para http://localhost:5173/bienvenida
# o sin navegador:
uv run python manage.py monali_init --organizacion "Consultorio" --email tu@ejemplo.mx
cd .. && make seed                               # pacientes, expedientes y citas de 30 días
```

Otros comandos (`make help` los lista todos):

| Comando | Qué hace |
| --- | --- |
| `make test` | vitest y pytest con SQLite (cobertura 100 % en crypto, bitácora y permisos) |
| `make test-pg` | pytest contra un PostgreSQL temporal en Docker |
| `make e2e` | Playwright + axe contra el build real |
| `make lint` / `make typecheck` | ruff, bandit, eslint / mypy, tsc |
| `make audit` / `make scan` | pip-audit y npm audit / Trivy |
| `make check` | toda la puerta de calidad, antes de cada PR |

Más detalles en [`CONTRIBUTING.md`](CONTRIBUTING.md) (los commits llevan firma DCO).

## Licencia

[AGPL-3.0](LICENSE) con términos adicionales (sección 7) en [`NOTICE`](NOTICE): las
obras derivadas deben mostrar el texto **"Basado en Monali"** y no pueden usar el
nombre "Monali" como marca.

Seguridad: [`SECURITY.md`](SECURITY.md) · Conducta: [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
