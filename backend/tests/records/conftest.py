"""Un "navegador" por usuario: hace en Python lo que hará el frontend (apps.records.client)."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.crypto import envelope as env
from apps.crypto import keys, services
from apps.crypto.models import OrgKey, OrgKeyGrant
from apps.orgs.models import Organization, Role
from apps.patients.models import Patient
from apps.patients.services import set_data
from tests.conftest import PASSWORD, post


@dataclass
class Clinician:
    user: User
    http: Client
    public: bytes
    private: bytes

    def org_key(self) -> tuple[bytes, str]:
        grant = OrgKeyGrant.unscoped.select_related("org_key").get(user=self.user)
        return env.open_sealed(self.public, self.private, bytes(grant.env)), grant.org_key.key_id

    def record_keys(self, uid: Any) -> dict[str, bytes]:
        """key_id -> llave del expediente, abriendo mis entregas."""
        detail = self.http.get(f"/api/expedientes/{uid}").json()
        return {
            k["key_id"]: env.open_sealed(self.public, self.private, keys.b64d(k["sobre"]))
            for k in detail["llaves"]
        }

    def post(self, url: str, data: Any = None, method: str = "post") -> Any:
        return post(self.http, url, data, method)


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(mode=Organization.Mode.MULTI)


@pytest.fixture
def clinician(org: Organization, make_member: Callable[..., User]) -> Callable[..., Clinician]:
    def make(role: str = Role.TERAPEUTA) -> Clinician:
        user = make_member(org, role)
        bundle, _secrets = keys.build_user_bundle(PASSWORD, ops=1, mem=8192)
        services.register_user_keys(user, bundle)
        services.grant_org_key(org, user)
        master = keys.derive_master(PASSWORD, keys.b64d(bundle["kdf"]["salt"]), 1, 8192)
        private = env.decrypt(
            keys.subkey(master, keys.WRAP), keys.b64d(bundle["privada"]), keys.PRIVATE_KEY_CONTEXT
        )
        http = Client()
        http.force_login(user)
        return Clinician(user, http, keys.b64d(bundle["publica"]), private)

    return make


@pytest.fixture
def patient(org: Organization) -> Callable[..., Patient]:
    def make(name: str = "Ana") -> Patient:
        p = Patient(organization=org)
        set_data(p, {"nombres": name, "apellidos": "Prueba"})
        p.save()
        return p

    return make


def org_key_id(org: Organization) -> str:
    key_id: str = OrgKey.unscoped.get(organization=org).key_id
    return key_id
