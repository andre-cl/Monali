#!/bin/sh
# Arranque del contenedor: clave secreta, migraciones y procesos (web y/o worker).
set -eu

# 1. Clave secreta: si no das MONALI_SECRET_KEY, se genera una vez en el volumen.
#    Django la lee de MONALI_SECRET_KEY_FILE (definida en el Dockerfile), así también
#    funciona `docker compose exec monali python manage.py ...`.
if [ -z "${MONALI_SECRET_KEY:-}" ] && [ ! -s "$MONALI_SECRET_KEY_FILE" ]; then
  (umask 077 && python -c "import secrets; print(secrets.token_urlsafe(64))" > "$MONALI_SECRET_KEY_FILE")
  echo "monali: se generó una clave secreta nueva en $MONALI_SECRET_KEY_FILE"
fi

# 1b. Llave maestra del servidor (cifra secretos TOTP y, en modo estándar, la llave de
#     organización). Se genera una vez en el volumen. RESPÁLDALA APARTE: sin ella no se
#     descifra lo que protege, y junto a la base en el mismo respaldo protege menos.
if [ -z "${MONALI_MASTER_KEY:-}" ] && [ ! -s "$MONALI_MASTER_KEY_FILE" ]; then
  (umask 077 && python -c "import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b'=').decode())" > "$MONALI_MASTER_KEY_FILE")
  echo "monali: se generó una llave maestra nueva en $MONALI_MASTER_KEY_FILE (respáldala aparte)"
fi

# 1c. Restos de un respaldo o una restauración que murió a la mitad (SIGKILL, apagón): ahí
#     queda en claro la base (correos, nombres de usuario, bitácora). Al arrancar no hay
#     ninguno en curso, así que se borran.
rm -rf "${TMPDIR:-/tmp}"/monali-respaldo-* "${TMPDIR:-/tmp}"/monali-restaurar-* "${TMPDIR:-/tmp}"/monali-descarga-*

# 2. Base de datos al día. Si falta una variable, Django muestra aquí el mensaje claro.
python manage.py migrate --noinput

# 2b. Si nadie ha configurado la instalación, imprime el token del asistente web de un
#     solo uso (o crea todo con `python manage.py monali_init`).
python manage.py monali_init --token

# 3. Procesos. MONALI_PROCESSES=web,worker (por defecto), solo web o solo worker.
processes=${MONALI_PROCESSES:-web,worker}
pids=""

case ",$processes," in *,web,*)
  # 2 × núcleos + 1 (mientras uno espera al disco, otro usa la CPU), máximo 5: con SQLite hay un
  # solo escritor y cada petición escribe en la bitácora; más procesos solo esperan el candado
  # (con 33 hubo «database is locked»).
  workers=$((2 * $(nproc) + 1))
  [ "$workers" -gt 5 ] && workers=5
  # Sin la consulta (?q=, ?email=) ni el Referer: llevan nombres de pacientes y correos.
  gunicorn config.wsgi \
    --bind "0.0.0.0:${MONALI_PORT:-8000}" \
    --workers "${MONALI_WEB_WORKERS:-$workers}" \
    --timeout "${MONALI_WEB_TIMEOUT:-300}" \
    --access-logfile - \
    --access-logformat '%(h)s %(t)s "%(m)s %(U)s %(H)s" %(s)s %(b)s %(L)ss' &
  pids="$pids $!"
esac

case ",$processes," in *,worker,*)
  python manage.py db_worker &
  pids="$pids $!"
  # Supresión ARCO: al arrancar y luego una vez al día. Un bucle y no cron porque cron
  # necesita root y aquí corremos como monali. Si falla, se reintenta al día siguiente.
  (
    while :; do
      python manage.py monali_suprimir_vencidos || echo "monali: falló monali_suprimir_vencidos" >&2
      sleep 86400
    done
  ) &
  pids="$pids $!"
  # Respaldo programado: cada hora revisa si el último tiene más de 23 h (sin destino o sin
  # frase no hace nada). Restaurar es aparte: monali_restaurar o /bienvenida.
  (
    while :; do
      python manage.py monali_respaldar --si-toca || echo "monali: falló monali_respaldar" >&2
      sleep 3600
    done
  ) &
  pids="$pids $!"
  # Recordatorios de cita a 24 h: cada 15 min (una cita avisa una sola vez).
  (
    while :; do
      python manage.py monali_recordar || echo "monali: falló monali_recordar" >&2
      sleep 900
    done
  ) &
  pids="$pids $!"
  # Suscripciones por Telegram: cada minuto lee el bot (sin bot configurado no hace nada).
  # Consulta periódica y no webhook: funciona aunque Monali no se vea desde internet.
  (
    while :; do
      python manage.py monali_telegram || echo "monali: falló monali_telegram" >&2
      sleep 60
    done
  ) &
  pids="$pids $!"
esac

if [ -z "$pids" ]; then
  echo "monali: MONALI_PROCESSES='$processes' no incluye web ni worker" >&2
  exit 64
fi

# Docker manda SIGTERM al detener: lo pasamos a los hijos para que cierren limpio.
trap 'kill -TERM $pids 2>/dev/null' TERM INT

# Si cualquiera de los procesos termina, salimos para que Docker reinicie todo
# (mejor reiniciar que quedar con la web viva y el worker muerto sin que nadie lo note).
while :; do
  for pid in $pids; do
    if ! kill -0 "$pid" 2>/dev/null; then
      wait "$pid" && status=0 || status=$?
      kill -TERM $pids 2>/dev/null || true
      wait
      exit "$status"
    fi
  done
  sleep 2
done
