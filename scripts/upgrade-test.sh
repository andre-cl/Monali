#!/usr/bin/env bash
# Actualización probada (fase 14f): por cada etiqueta v*, crea una base con ESE código (org,
# admin y pacientes sintéticos) y la actualiza con el código actual. Uso: upgrade-test.sh sqlite|postgres
# Necesita uv y git con las etiquetas; con postgres, también Docker.
set -euo pipefail

db=${1:?uso: upgrade-test.sh sqlite|postgres}
repo=$(git rev-parse --show-toplevel)
tmp=$(mktemp -d)
pg_name=monali-upgrade-pg
pg_port=${UPGRADE_PG_PORT:-55433}
tag=""

cleanup() {
  status=$?
  [ $status -ne 0 ] && [ -n "$tag" ] && echo "upgrade-test ($db): falló la actualización desde $tag" >&2
  [ "$db" = postgres ] && docker rm -f "$pg_name" >/dev/null 2>&1
  for wt in "$tmp"/v*/; do [ -d "$wt" ] && git -C "$repo" worktree remove --force "$wt"; done
  rm -rf "$tmp"
  exit $status
}
trap cleanup EXIT

unset VIRTUAL_ENV  # cada versión usa el entorno de su propio backend/
# Lo mismo para la versión vieja y la nueva: así la nueva abre lo que cifró la vieja.
export DJANGO_SETTINGS_MODULE=config.settings.dev
export MONALI_SECRET_KEY=upgrade-test-solo-local-upgrade-test-solo-local-upgrade-test-x0
export MONALI_MASTER_KEY=$(python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).rstrip(b'=').decode())")
export MONALI_INIT_PASSWORD="Actualizar-con-datos-sinteticos-1"
export MONALI_UPGRADE_EMAIL=admin@ejemplo.test

if [ "$db" = postgres ]; then
  docker rm -f "$pg_name" >/dev/null 2>&1 || true
  docker run -d --rm --name "$pg_name" -p "127.0.0.1:$pg_port:5432" \
    -e POSTGRES_PASSWORD=pruebas postgres:16-alpine >/dev/null
  # Por TCP: el servidor temporal de la inicialización solo escucha en el socket y luego se reinicia.
  for _ in $(seq 30); do docker exec "$pg_name" pg_isready -q -h 127.0.0.1 -U postgres && break; sleep 1; done
fi

for tag in $(git -C "$repo" tag -l 'v*' --sort=v:refname); do
  # Las primeras etiquetas (el esqueleto) no tienen instalación: nada que actualizar.
  if ! git -C "$repo" cat-file -e "$tag:backend/apps/orgs/management/commands/monali_init.py" 2>/dev/null; then
    echo "== $db: $tag sin monali_init, se omite"; continue
  fi
  echo "== $db: $tag -> actual"
  name=${tag//./_}
  old="$tmp/$tag"
  git -C "$repo" worktree add --quiet --detach "$old" "$tag"
  if [ "$db" = postgres ]; then
    docker exec "$pg_name" createdb -U postgres "$name"
    export MONALI_DATABASE_URL="postgres://postgres:pruebas@127.0.0.1:$pg_port/$name"
  else
    export MONALI_DATABASE_URL="sqlite:///$tmp/$name.sqlite3"
  fi
  export MONALI_BITACORA_ANCLA="$tmp/$name.ancla"

  # Con el código viejo: lo que tendría una instalación real de esa versión.
  (
    cd "$old/backend"
    uv sync --quiet --frozen
    uv run --frozen python manage.py migrate -v0
    uv run --frozen python manage.py monali_init --organizacion "Consultorio Sintético" \
      --email "$MONALI_UPGRADE_EMAIL" --nombre "Ana Prueba" >/dev/null
    if [ -f apps/patients/management/commands/monali_seed.py ]; then
      uv run --frozen python manage.py monali_seed --pacientes 5 --semilla 1 >/dev/null
    fi
  )

  # Con el código actual: migrar y revisar que todo siga abriendo.
  (
    cd "$repo/backend"
    uv run --frozen python manage.py migrate -v0
    uv run --frozen python manage.py migrate --check -v0
    uv run --frozen python manage.py monali_verify_audit
    uv run --frozen python "$repo/scripts/verificar_actualizacion.py"
  )
  git -C "$repo" worktree remove --force "$old"
done
tag=""
echo "upgrade-test ($db): todas las versiones etiquetadas se actualizan"
