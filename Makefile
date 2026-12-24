# Atajos del proyecto. `make help` lista los comandos.
# Requisitos: uv, node 24+ (npm) y Docker. Para Monali Lite: Rust (rustup) y cargo-deny.

SHELL := /bin/bash
.DEFAULT_GOAL := help

UV       := uv run --project backend
NPM      := npm --prefix frontend
PG_IMAGE := postgres:16-alpine
PG_PORT  := 55432
PG_NAME  := monali-test-pg
TRIVY    := aquasec/trivy:0.76.2
SEMGREP  := semgrep/semgrep:1.187.0
ZAP      := ghcr.io/zaproxy/zaproxy:2.17.1
ZAP_TARGET ?= http://localhost:8000/
# Si tus contenedores no resuelven DNS (pasa en algunos Fedora con firewalld):
#   make scan DOCKER_RUN_FLAGS=--network=host
DOCKER_RUN_FLAGS ?=
# Prueba de carga (fase 14d). Cuenta y contraseña sintéticas de la base de carga.
CARGA_PORT ?= 8870
CARGA_EMAIL ?= carga@ejemplo.invalid
CARGA_PASSWORD ?= caballo-bateria-grapa-correcta-sintetica
CARGA_TIEMPO ?= 5m

.PHONY: help install dev seed test test-pg e2e lint typecheck audit scan semgrep zap carga upgrade-test docs docs-serve lite lite-check lite-muestras lite-pdf lite-paquete check up down pdf-referencias

help: ## Muestra esta ayuda
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

install: ## Instala dependencias y los ganchos de pre-commit
	cd backend && uv sync
	$(NPM) ci
	$(UV) pre-commit install

dev: ## Django (8000) + Vite (5173) con recarga automática
	cd backend && uv run python manage.py migrate --noinput
	@trap 'kill 0' INT TERM EXIT; \
	  (cd backend && uv run python manage.py runserver 127.0.0.1:8000) & \
	  $(NPM) run dev & \
	  wait

seed: ## Datos sintéticos en dev: pacientes, expedientes, 8 semanas de historial y una cita por hora (9 a 18) de hoy a 30 días
	cd backend && uv run python manage.py monali_seed --cada-hora

# Bitácora y permisos exigen 100 % de cobertura (puerta de calidad común).
COV_100 := apps/audit/*,apps/crypto/*,apps/country_mx/curp.py,apps/country_mx/cedula.py,apps/orgs/permissions.py,apps/orgs/checks.py,apps/orgs/scope.py,apps/templates_engine/validation.py

test: ## vitest (frontend) y pruebas con SQLite (backend)
	# Primero el frontend: deja los PDF de muestra que revisa backend/tests/pdf.
	$(NPM) test
	cd backend && uv run pytest && uv run coverage report --fail-under=100 --include='$(COV_100)'

fuzz-public: ## Schemathesis con miles de peticiones contra la API pública de reservas (fase 10b)
	cd backend && MONALI_FUZZ_EJEMPLOS=2000 uv run pytest tests/scheduling/test_public_openapi.py --no-cov -q

pdf-referencias: ## Vuelve a generar las imágenes de referencia de los PDF (cambio de plantilla a propósito)
	$(NPM) test -- src/pdf/muestras.test.ts
	cd backend && MONALI_PDF_REFERENCIAS=1 uv run pytest tests/pdf --no-cov -q

test-pg: ## Pruebas del backend contra un PostgreSQL temporal en Docker (necesita pg_dump)
	@command -v pg_dump >/dev/null && command -v pg_restore >/dev/null && command -v psql >/dev/null || \
	  { echo "Faltan pg_dump/pg_restore/psql (respaldos): instala el cliente de PostgreSQL 16 o más nuevo."; exit 1; }
	@docker rm -f $(PG_NAME) >/dev/null 2>&1 || true
	docker run -d --rm --name $(PG_NAME) -p 127.0.0.1:$(PG_PORT):5432 \
	  -e POSTGRES_PASSWORD=pruebas -e POSTGRES_DB=monali $(PG_IMAGE) >/dev/null
	@trap 'docker rm -f $(PG_NAME) >/dev/null' EXIT; \
	  for i in $$(seq 30); do docker exec $(PG_NAME) pg_isready -q -U postgres -d monali && break; sleep 1; done; \
	  cd backend && MONALI_DATABASE_URL=postgres://postgres:pruebas@127.0.0.1:$(PG_PORT)/monali uv run pytest

lint: ## ruff, bandit y eslint
	$(UV) ruff check backend
	$(UV) ruff format --check backend
	$(UV) bandit -q -c backend/pyproject.toml -r backend
	$(NPM) run lint

typecheck: ## mypy y tsc
	cd backend && uv run mypy .
	$(NPM) run typecheck

audit: ## Vulnerabilidades conocidas en las dependencias
	# El modelo de spaCy se instala por URL (no está en PyPI) y pip-audit no lo acepta; su hash
	# queda fijo en uv.lock y no trae código propio más allá de spaCy, que sí se audita.
	cd backend && uv export --quiet --frozen --no-dev --no-emit-project --no-emit-package es-core-news-lg \
	  -o .requirements-audit.txt \
	  && uv run pip-audit --strict --disable-pip -r .requirements-audit.txt; \
	  status=$$?; rm -f .requirements-audit.txt; exit $$status
	# Bloquea por lo que llega al navegador; las herramientas de construcción (vite, vitest) se
	# reportan sin bloquear: a veces sale un aviso sin versión corregida que no toca la app.
	$(NPM) audit --omit=dev --audit-level=high
	$(NPM) audit --audit-level=high || echo "aviso: hay avisos en herramientas de desarrollo (no bloquean; revísalos)"

semgrep: ## Análisis estático (Python, Django, TypeScript, React, secretos); excepciones en .semgrepignore
	docker run --rm $(DOCKER_RUN_FLAGS) -v "$(CURDIR)":/src:ro -w /src $(SEMGREP) semgrep scan --error --metrics=off \
	  --config p/python --config p/django --config p/typescript --config p/react --config p/secrets

# ZAP escribe en su carpeta de trabajo: se le da una temporal con las reglas.
zap: ## ZAP baseline contra Monali ya levantada (make up); cualquier aviso no justificado en .zap/rules.tsv falla
	@dir=$$(mktemp -d) && cp .zap/rules.tsv $$dir/ && chmod -R a+rwx $$dir && \
	  docker run --rm --network host -v $$dir:/zap/wrk:rw $(ZAP) zap-baseline.py -t $(ZAP_TARGET) -c rules.tsv; \
	  status=$$?; rm -rf $$dir 2>/dev/null; exit $$status

scan: semgrep ## Trivy sobre el repositorio (dependencias, Dockerfile, secretos)
	docker run --rm $(DOCKER_RUN_FLAGS) -v monali-trivy-cache:/root/.cache -v "$(CURDIR)":/repo:ro $(TRIVY) fs --no-progress --exit-code 1 \
	  --severity HIGH,CRITICAL --ignore-unfixed --scanners vuln,misconfig,secret \
	  --skip-dirs /repo/frontend/node_modules --skip-dirs /repo/backend/.venv /repo

# Fuera de `check`: tarda varios minutos (instala el backend de cada versión). Corre en la CI.
upgrade-test: ## Actualiza desde cada versión etiquetada a este código y revisa que los datos abran (SQLite y PostgreSQL)
	scripts/upgrade-test.sh sqlite
	scripts/upgrade-test.sh postgres

e2e: ## Playwright + axe contra Django real (SQLite temporal) con el build del frontend
	$(NPM) run build
	cd frontend && npx playwright test

carga: ## Locust: 30 usuarios y 5,000 pacientes sintéticos; falla si un p95 pasa de 500 ms (CARGA_HOST: otra instancia)
	@export CARGA_EMAIL='$(CARGA_EMAIL)' CARGA_PASSWORD='$(CARGA_PASSWORD)' CARGA_PORT=$(CARGA_PORT); \
	  host=$${CARGA_HOST:-}; \
	  if [ -z "$$host" ]; then \
	    host=http://127.0.0.1:$(CARGA_PORT); \
	    backend/loadtest/server.sh & server=$$!; trap 'kill $$server 2>/dev/null' EXIT; \
	    until curl -sf $$host/health >/dev/null; do kill -0 $$server || exit 1; sleep 2; done; \
	  fi; \
	  cd backend && uv run --group carga locust -f loadtest/locustfile.py --host $$host --headless \
	    -u 30 -r 1 -t $(CARGA_TIEMPO) --only-summary --csv var/carga/resultado

docs: ## Construye el manual (MkDocs, docs/user) y falla con enlaces rotos o páginas fuera del menú
	cd backend && NO_MKDOCS_2_WARNING=1 uv run --group docs mkdocs build -f ../mkdocs.yml  # sin -q: con él strict no cuenta los avisos

docs-serve: ## Muestra el manual en http://127.0.0.1:8000 mientras lo editas
	cd backend && NO_MKDOCS_2_WARNING=1 uv run --group docs mkdocs serve -f ../mkdocs.yml

lite: ## Abre Monali Lite (escritorio, Rust) con datos en lite/target/datos
	cd lite && MONALI_LITE_DIR=$(CURDIR)/lite/target/datos cargo run -p monali-lite

lite-check: ## Monali Lite: formato, clippy, pruebas, licencias y avisos de seguridad
	cd lite && cargo fmt --check
	cd lite && cargo clippy --locked --workspace --all-targets -- -D warnings
	cd lite && cargo test --locked --workspace
	cd lite && cargo deny check

lite-muestras: ## Vuelve a escribir lo sintético con lo que Monali y Lite prueban que coinciden, y la base de la versión actual
	node scripts/lite-claves.mjs
	cd lite && cargo run --locked -p monali-nucleo --example muestra
	cd lite && MONALI_MUESTRA_BASE=1 cargo test --locked -p monali-nucleo --lib muestra_de_
	MONALI_MUESTRA_LITE=1 $(NPM) test -- src/export/lite.test.ts src/pdf/muestras.test.ts
	cd backend && MONALI_MUESTRA_LITE=1 uv run pytest tests/finance/test_lite.py --no-cov -q

lite-pdf: ## Compara los PDF que arma Monali Lite con las imágenes de los de Monali
	rm -rf lite/target/pdf && mkdir -p lite/target/pdf
	cd lite && MONALI_PDF_SALIDA=$(CURDIR)/lite/target/pdf cargo test --locked -p monali-nucleo --test compatible
	cd backend && MONALI_PDF_MUESTRAS=$(CURDIR)/lite/target/pdf uv run pytest tests/pdf --no-cov -q -k "reference and not resumen"

lite-paquete: ## AppImage de Monali Lite (Windows y macOS: .github/workflows/lite.yml)
	lite/app/appimage.sh

check: lint typecheck test test-pg e2e audit scan docs lite-check ## Puerta de calidad completa antes de cada PR

up: ## Construye y levanta Monali con Docker (SQLite)
	docker compose up -d --build
	@echo "Monali en http://localhost:8000  (salud: /health)"

down: ## Detiene los contenedores (conserva los datos)
	docker compose down
