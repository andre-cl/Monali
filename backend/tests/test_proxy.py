"""Revisión fases 1-3, plausible 2: X-Forwarded-Proto solo vale si lo pone un proxy de confianza."""

from ipaddress import ip_network
from typing import Any

import pytest
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory

from config.proxy import ForwardedProtoMiddleware


def _seen(remote: str) -> str | None:
    request = RequestFactory().get("/", REMOTE_ADDR=remote, HTTP_X_FORWARDED_PROTO="https")
    seen: list[str | None] = []

    def view(req: HttpRequest) -> HttpResponse:
        seen.append(req.META.get("HTTP_X_FORWARDED_PROTO"))
        return HttpResponse()

    ForwardedProtoMiddleware(view)(request)
    return seen[0]


@pytest.mark.parametrize(("remote", "expected"), [("172.30.80.10", "https"), ("203.0.113.5", None)])
def test_only_trusted_proxies_say_the_request_was_https(
    settings: Any, remote: str, expected: str | None
) -> None:
    settings.PROXIES_CONFIABLES = [ip_network("172.30.80.10/32")]
    assert _seen(remote) == expected


def test_without_configured_proxies_nothing_changes(settings: Any) -> None:
    settings.PROXIES_CONFIABLES = []  # un proxy propio sin configurar: quitarlo haría un bucle de redirección
    assert _seen("203.0.113.5") == "https"
