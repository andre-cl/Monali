# syntax=docker/dockerfile:1

# ---------- Etapa 1: compilar el frontend ----------
# --platform=$BUILDPLATFORM: el JavaScript compilado es igual en amd64 y arm64, así que
# se compila una sola vez en la arquitectura de quien construye (rápido, sin emulación).
FROM --platform=$BUILDPLATFORM node:24-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS frontend
# Misma estructura que el repositorio: las pruebas de cifrado leen ../spec/crypto-vectors.json
# y `tsc -b` (parte del build) las revisa también.
WORKDIR /repo/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY spec/ ../spec/
COPY frontend/ ./
RUN npm run build

# ---------- Etapa opcional: CLIs de los planes de suscripción ----------
# Solo con MONALI_IA_CLI=1; sin él, /out queda vacío y la imagen final no crece. Sin
# --platform=$BUILDPLATFORM: node y los binarios de codex y copilot son de la arquitectura final.
# Versiones fijadas: las banderas que apagan las herramientas (providers._cli_argv) se verificaron
# con estas; al subirlas, vuelve a revisarlas con --help.
FROM node:24-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS ia-cli
ARG MONALI_IA_CLI=
RUN mkdir -p /out && if [ -n "$MONALI_IA_CLI" ]; then \
      npm install -g --prefix /out --no-audit --no-fund \
        @anthropic-ai/claude-code@2.1.337 @openai/codex@0.175.0 \
        @google/gemini-cli@0.73.0 @github/copilot@1.0.124 \
   && cp /usr/local/bin/node /out/bin/ \
   && npm cache clean --force; fi

# ---------- Etapa 2: imagen final de Python ----------
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 /uv /bin/uv

# Parches de seguridad de Debian publicados después de la imagen base, y pg_dump/pg_restore
# para respaldar instalaciones con PostgreSQL. La CI pasa la fecha en PARCHES_DEL_DIA
# para que su caché no reutilice un apt-get upgrade viejo.
ARG PARCHES_DEL_DIA
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/*

# MONALI_SECRET_KEY_FILE y MONALI_MASTER_KEY_FILE son RUTAS en el volumen, no las claves:
# Trivy lo marca solo por el nombre.
# trivy:ignore:DS-0031
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH:/opt/ia-cli/bin \
    DJANGO_SETTINGS_MODULE=config.settings.prod \
    MONALI_FRONTEND_DIST=/app/frontend/dist \
    MONALI_STATIC_ROOT=/app/static \
    MONALI_DATABASE_URL=sqlite:////data/monali.sqlite3 \
    MONALI_SECRET_KEY_FILE=/data/secret_key \
    MONALI_MASTER_KEY_FILE=/data/master_key \
    MONALI_ADJUNTOS_DIR=/data/adjuntos \
    MONALI_BITACORA_ANCLA=/data/bitacora.ancla

WORKDIR /app/backend

# Primero solo las dependencias: si no cambian, Docker reutiliza esta capa.
# MONALI_IA=1 agrega Presidio + spaCy (unos 700 MB) para la IA en modo estándar;
# sin él la imagen no crece y la IA solo se enciende en E2E.
ARG MONALI_IA=
COPY backend/pyproject.toml backend/uv.lock ./
# --no-cache: la caché de uv no sirve en la imagen y pesaba tanto como el entorno.
RUN uv sync --frozen --no-cache --no-default-groups --no-install-project ${MONALI_IA:+--group ai}

COPY backend/ ./
# Esquemas de plantillas y pruebas, y las incluidas: el backend los lee de /app/spec y /app/content.
COPY spec/template-schema.json spec/assessment-schema.json spec/consent-schema.json /app/spec/
COPY content/ /app/content/
COPY --from=frontend /repo/frontend/dist /app/frontend/dist
COPY docker/entrypoint.sh /usr/local/bin/monali-entrypoint
COPY --from=ia-cli /out/ /opt/ia-cli/

# collectstatic necesita settings válidos; la clave aquí es temporal y no se guarda.
# pip no se usa en producción (las dependencias viven en /app/.venv) y trae librerías
# propias con vulnerabilidades conocidas, así que se desinstala.
RUN MONALI_SECRET_KEY=solo-para-collectstatic-solo-para-collectstatic-x0 \
    MONALI_ALLOWED_HOSTS=localhost \
    MONALI_MASTER_KEY=c29sby1wYXJhLWNvbGxlY3RzdGF0aWMtbm8tdXNhciE \
    python manage.py collectstatic --noinput \
 && /usr/local/bin/python -m pip uninstall --yes --root-user-action=ignore pip \
 && groupadd --system --gid 10001 monali \
 && useradd --system --uid 10001 --gid monali --home-dir /data --no-create-home monali \
 && mkdir -p /data && chown monali:monali /data

USER monali
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status != 200)"]

ENTRYPOINT ["monali-entrypoint"]
