"""Prueba de carga (fase 14d): 30 terapeutas sobre 5,000 pacientes sintéticos.

Cada usuario simulado entra como lo hace el navegador (deriva la llave de acceso con
Argon2id) y repite lo de un día de consulta. Falla si hay errores o si el p95 global o
de alguna ruta pasa de CARGA_P95_MS. Cómo correrla: `make carga`.
"""

import os
import random
from datetime import date, timedelta
from functools import cache
from typing import Any

from faker import Faker
from locust import HttpUser, between, events, task

from apps.crypto.keys import access_key, b64d, derive_master

EMAIL = os.environ["CARGA_EMAIL"]
PASSWORD = os.environ["CARGA_PASSWORD"]
P95_MS = int(os.environ.get("CARGA_P95_MS", "500"))
fake = Faker("es_MX")
PATIENTS: list[dict[str, Any]] = []
SETUP = "preparar:"  # peticiones para armar la prueba, fuera de la mezcla y del umbral


@cache
def _access(salt: str, ops: int, mem: int) -> str:
    # Argon2id tarda ~1 s y gasta 64 MiB: una vez por proceso, no por usuario simulado.
    return access_key(derive_master(PASSWORD, b64d(salt), ops, mem))


class Terapeuta(HttpUser):
    wait_time = between(1, 5)

    def on_start(self) -> None:
        kdf = self.client.get("/api/auth/kdf", params={"email": EMAIL}, name="/api/auth/kdf").json()
        self.client.get("/api/auth/csrf")
        self.client.headers["X-CSRFToken"] = self.client.cookies["csrftoken"]
        login = {"email": EMAIL, "password": _access(kdf["salt"], kdf["ops"], kdf["mem"])}
        self.client.post("/api/auth/login", json=login).raise_for_status()
        self.client.headers["X-CSRFToken"] = self.client.cookies["csrftoken"]  # el login lo rota
        if not PATIENTS:  # la lista entera, una vez por proceso, para elegir pacientes al azar
            PATIENTS.extend(self.client.get("/api/pacientes", name=f"{SETUP} /api/pacientes").json())
        self.patient_ids = [p["id"] for p in PATIENTS]
        self.surnames = list({p["apellidos"].split()[0] for p in PATIENTS[:200]})
        self.client.get("/api/pacientes", params={"limite": 1}, name="/api/pacientes?limite=1")  # recorrido

    @task(4)
    def mi_dia(self) -> None:
        self.client.get("/api/mi-dia")

    @task(3)
    def agenda_semana(self) -> None:
        monday = date.today() - timedelta(days=date.today().weekday())
        params = {"desde": monday.isoformat(), "hasta": (monday + timedelta(days=6)).isoformat()}
        self.client.get("/api/agenda/citas", params=params, name="/api/agenda/citas")

    @task(3)
    def expediente(self) -> None:
        patient = random.choice(self.patient_ids)  # noqa: S311  # nosec B311
        records = self.client.get(
            "/api/expedientes", params={"paciente": patient}, name="/api/expedientes?paciente"
        ).json()
        for rec in records[:1]:
            base = f"/api/expedientes/{rec['uid']}"
            self.client.get(base, name="/api/expedientes/[uid]")
            self.client.get(f"{base}/notas", name="/api/expedientes/[uid]/notas")
            self.client.get(f"{base}/secciones/historia", name="/api/expedientes/[uid]/secciones/historia")

    @task(2)
    def lista_pacientes(self) -> None:
        self.client.get("/api/pacientes", params={"limite": 50}, name="/api/pacientes?limite=50")

    @task(2)
    def buscar_paciente(self) -> None:
        q = random.choice(self.surnames)  # noqa: S311  # nosec B311
        self.client.get("/api/pacientes", params={"q": q, "limite": 50}, name="/api/pacientes?q&limite=50")

    @task(1)
    def panel(self) -> None:
        self.client.get("/api/panel")

    @task(1)
    def finanzas(self) -> None:
        today = date.today()
        params = {"desde": today.replace(day=1).isoformat(), "hasta": today.isoformat()}
        self.client.get("/api/finanzas/resumen", params=params, name="/api/finanzas/resumen")

    @task(1)
    def alta_paciente(self) -> None:
        # Sintético (regla 1): Faker es_MX, como monali_seed.
        body = {"nombres": fake.first_name(), "apellidos": f"{fake.last_name()} {fake.last_name()}"}
        self.client.post("/api/pacientes", json=body)


@events.quitting.add_listener
def _gate(environment: Any, **_kwargs: Any) -> None:
    """Código de salida 1 si algo falló o si un p95 rebasa CARGA_P95_MS: make carga pasa o no pasa."""
    stats = environment.stats
    slow = [
        f"{s.method} {s.name}: p95 {s.get_response_time_percentile(0.95):.0f} ms"
        for s in [*stats.entries.values(), stats.total]
        if s.num_requests and not s.name.startswith(SETUP) and s.get_response_time_percentile(0.95) > P95_MS
    ]
    for line in slow:
        print(f"LENTO (> {P95_MS} ms) {line}")
    if stats.total.num_failures:
        print(f"FALLOS: {stats.total.num_failures}")
    if slow or stats.total.num_failures:
        environment.process_exit_code = 1
