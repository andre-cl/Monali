#!/usr/bin/env bash
# Rehace tests/transfers/v0_6.monali-respaldo: una base SQLite con el esquema y los datos
# SINTÉTICOS de v0.6.0, empaquetada con el formato de respaldo actual. Solo hace falta
# volver a correrlo si cambia el formato del archivo (apps/crypto/backup.py).
#   bash backend/tests/transfers/hacer_fixture_v06.sh
set -euo pipefail

BACKEND=$(cd "$(dirname "$0")/../.." && pwd)
PY="$BACKEND/.venv/bin/python"
WORK=$(mktemp -d)
trap 'git -C "$BACKEND" worktree remove --force "$WORK/v06" 2>/dev/null; rm -rf "$WORK"' EXIT

git -C "$BACKEND" worktree add --detach "$WORK/v06" v0.6.0 >/dev/null

export DJANGO_SETTINGS_MODULE=config.settings.prod
export MONALI_SECRET_KEY="xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-fixture"
export MONALI_ALLOWED_HOSTS=localhost
export MONALI_DATABASE_URL="sqlite:///$WORK/monali.sqlite3"
export MONALI_MASTER_KEY=AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8  # bytes(range(32)), la de las pruebas
export MONALI_ADJUNTOS_DIR="$WORK/adjuntos"
export MONALI_INIT_PASSWORD=clave-sintetica-de-prueba-123
export MONALI_RESPALDO_DESTINO="file://$WORK/destino"

# 1. Base de v0.6.0 con su propio código.
(cd "$WORK/v06/backend" \
  && "$PY" manage.py migrate --noinput >/dev/null \
  && "$PY" manage.py monali_init --organizacion "Consultorio Sintético" --email admin@example.test >/dev/null \
  && "$PY" manage.py monali_seed --pacientes 5 --semilla 6 --si-en-produccion >/dev/null)

# 2. Empaquetada con el código actual (sin migrar: v0.6 no tiene la tabla de la llave).
(cd "$BACKEND" && "$PY" manage.py shell -c "
from apps.crypto.backup import new_key
from apps.transfers import services
services.current_key = lambda: new_key('frase-sintetica-de-prueba')
print(services.create_backup())
") >/dev/null

cp "$WORK"/destino/*.monali-respaldo "$BACKEND/tests/transfers/v0_6.monali-respaldo"
echo "listo: tests/transfers/v0_6.monali-respaldo"
