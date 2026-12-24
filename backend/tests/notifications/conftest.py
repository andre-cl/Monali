"""La API de Telegram y la de Meta, simuladas: las pruebas no salen a internet (pytest-socket)."""

import io
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from email.message import Message
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.orgs.models import Organization

TOKEN = "123456:AAH-token-sintetico_de-prueba"  # nosec B105  # forma de token de bot de Telegram


def http_error(code: int, body: dict[str, Any]) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://api", code, "error", Message(), io.BytesIO(json.dumps(body).encode())
    )


class FakeAPI:
    """Responde según el final de la URL. `calls` guarda (método, url, cuerpo, encabezados)."""

    max_timeout: float = 10

    def __init__(self) -> None:
        self.replies: dict[str, Any] = {}
        self.calls: list[tuple[str, str, Any, dict[str, str]]] = []

    def __call__(self, req: urllib.request.Request, timeout: float) -> io.BytesIO:
        assert timeout <= self.max_timeout
        body: Any = None
        if isinstance(req.data, bytes):
            try:
                body = json.loads(req.data)
            except ValueError:  # multipart (audio de la transcripción): los bytes tal cual
                body = req.data
        self.calls.append((req.get_method(), req.full_url, body, dict(req.header_items())))
        for suffix, reply in self.replies.items():
            if req.full_url.endswith(suffix):
                if isinstance(reply, Exception):
                    raise reply
                return io.BytesIO(json.dumps(reply).encode())
        raise AssertionError(f"petición inesperada: {req.full_url}")

    def bodies(self, suffix: str) -> list[Any]:
        return [body for _, url, body, _ in self.calls if url.endswith(suffix)]


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeAPI:
    fake = FakeAPI()
    monkeypatch.setattr("apps.notifications.channels.urlopen", fake)
    return fake


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org()


@pytest.fixture
def admin(org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]) -> Client:
    return login_as(make_member(org))
