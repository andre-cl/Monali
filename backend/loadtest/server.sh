#!/bin/sh
# Monali como en producción (DEBUG apagado, gunicorn) con 5,000 pacientes y ~125,000 notas sintéticas para Locust.
# La base se siembra una vez en var/carga/ y se reusa: sembrar tarda varios minutos.
set -eu
cd "$(dirname "$0")/.."
dir="$PWD/var/carga"
mkdir -p "$dir"
export DJANGO_SETTINGS_MODULE=config.settings.prod
export MONALI_DATABASE_URL="${MONALI_DATABASE_URL:-sqlite:///$dir/carga.sqlite3}"
export MONALI_HTTPS=false MONALI_ALLOWED_HOSTS="${MONALI_ALLOWED_HOSTS:-localhost}"
export MONALI_BITACORA_ANCLA="$dir/bitacora.ancla"
export MONALI_SECRET_KEY_FILE="$dir/secret_key" MONALI_MASTER_KEY_FILE="$dir/master_key"
export MONALI_INIT_PASSWORD="${CARGA_PASSWORD:?}"
# Llaves sintéticas propias de esta base, como las genera docker/entrypoint.sh.
umask 077
[ -s "$MONALI_SECRET_KEY_FILE" ] || uv run python -c "import secrets; print(secrets.token_urlsafe(64))" >"$MONALI_SECRET_KEY_FILE"
[ -s "$MONALI_MASTER_KEY_FILE" ] || uv run python -c "import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b'=').decode())" >"$MONALI_MASTER_KEY_FILE"
uv run python manage.py migrate -v0
if [ ! -e "$dir/sembrada" ]; then
  uv run python manage.py monali_init --organizacion "Consultorio de Carga" --email "${CARGA_EMAIL:?}" --nombre "Carga Sintética" >/dev/null
  uv run python manage.py monali_seed --pacientes 5000 --notas 25 --semilla 1 --cada-hora --si-en-produccion
  touch "$dir/sembrada"
fi
# CARGA_CPUS=2 limita gunicorn a dos núcleos: aproxima el VPS de 2 vCPU.
pin=""
[ "${CARGA_CPUS:-}" = 2 ] && pin="taskset -c 0,1"
# Mismo arranque que docker/entrypoint.sh (2 × núcleos + 1 workers, máximo 5).
workers=$((2 * $(nproc) + 1))
[ "$workers" -gt 5 ] && workers=5
exec $pin uv run gunicorn config.wsgi --bind "${CARGA_BIND:-127.0.0.1}:${CARGA_PORT:?}" \
  --workers "${MONALI_WEB_WORKERS:-$workers}" --timeout "${MONALI_WEB_TIMEOUT:-300}"
