#!/bin/sh
# Django real para Playwright: base SQLite nueva, una organización y el build de frontend/dist.
set -eu
dir=$(mktemp -d)
export DJANGO_SETTINGS_MODULE=config.settings.dev
export MONALI_DATABASE_URL="sqlite:///$dir/e2e.sqlite3"
export MONALI_BITACORA_ANCLA="$dir/bitacora.ancla"  # cada base nueva, su propia ancla
export MONALI_INIT_PASSWORD="${E2E_PASSWORD:?}"
cd "$(dirname "$0")/../../backend"
uv run python manage.py migrate -v0
if [ -n "${E2E_TOKEN:-}" ]; then
  # Instalación sin configurar (bienvenida.spec.ts): solo el token del asistente.
  uv run python manage.py monali_init --token >"$E2E_TOKEN"
else
  # La salida trae la llave de recuperación: la prueba de recuperar la lee de aquí.
  uv run python manage.py monali_init --organizacion "Consultorio Sintético" --email "${E2E_EMAIL:?}" --nombre "Ana Prueba" >"${E2E_KIT:?}"
fi
exec uv run python manage.py runserver "127.0.0.1:${E2E_PORT:?}" --noreload
