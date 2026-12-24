"""IP del cliente detrás de un proxy inverso."""

from ipaddress import ip_network

import pytest
from axes.helpers import get_client_ip_address
from django.http import HttpRequest
from django.test import RequestFactory, override_settings

from apps.audit.services import client_ip, record

CADDY = [ip_network("172.30.80.0/24")]


def _request(remote: str, forwarded: str | None = None) -> HttpRequest:
    request = RequestFactory().get("/")
    request.META["REMOTE_ADDR"] = remote
    if forwarded is not None:
        request.META["HTTP_X_FORWARDED_FOR"] = forwarded
    return request


def test_without_trusted_proxies_the_header_is_ignored() -> None:
    assert client_ip(_request("203.0.113.7", "6.6.6.6")) == "203.0.113.7"


@override_settings(PROXIES_CONFIABLES=CADDY)
def test_spoofed_entry_on_the_left_is_ignored() -> None:
    # El cliente manda 6.6.6.6; Caddy agrega la IP real a la derecha.
    assert client_ip(_request("172.30.80.2", "6.6.6.6, 203.0.113.7")) == "203.0.113.7"


@override_settings(PROXIES_CONFIABLES=CADDY)
def test_untrusted_direct_client_cannot_use_the_header() -> None:
    assert client_ip(_request("198.51.100.9", "6.6.6.6")) == "198.51.100.9"


@override_settings(PROXIES_CONFIABLES=[*CADDY, ip_network("10.0.0.0/8")])
def test_chain_of_trusted_proxies() -> None:
    assert client_ip(_request("172.30.80.2", "6.6.6.6, 203.0.113.7, 10.1.2.3")) == "203.0.113.7"


@override_settings(PROXIES_CONFIABLES=CADDY)
def test_all_trusted_returns_the_leftmost() -> None:
    assert client_ip(_request("172.30.80.2", "172.30.80.9")) == "172.30.80.9"


@override_settings(PROXIES_CONFIABLES=CADDY)
def test_trusted_proxy_without_header_returns_the_proxy() -> None:
    assert client_ip(_request("172.30.80.2")) == "172.30.80.2"


@override_settings(PROXIES_CONFIABLES=[ip_network("fd00::/8")])
def test_ipv6_proxy_and_client() -> None:
    assert client_ip(_request("fd00::2", "2001:db8::7")) == "2001:db8::7"


@override_settings(PROXIES_CONFIABLES=CADDY)
def test_ipv4_mapped_proxy_counts_as_trusted() -> None:
    assert client_ip(_request("::ffff:172.30.80.2", "203.0.113.7")) == "203.0.113.7"


@override_settings(PROXIES_CONFIABLES=CADDY)
def test_garbage_entry_stops_at_the_last_valid_hop() -> None:
    assert client_ip(_request("172.30.80.2", "203.0.113.7, desconocido")) == "172.30.80.2"


@override_settings(PROXIES_CONFIABLES=CADDY)
def test_axes_uses_the_same_ip() -> None:
    assert get_client_ip_address(_request("172.30.80.2", "203.0.113.7")) == "203.0.113.7"


@pytest.mark.django_db
@override_settings(PROXIES_CONFIABLES=CADDY)
def test_audit_records_the_real_ip() -> None:
    event = record("prueba.ip", request=_request("172.30.80.2", "203.0.113.7"))
    assert event.ip == "203.0.113.7"


@override_settings(PROXIES_CONFIABLES=CADDY)
def test_unreadable_remote_addr_is_not_trusted() -> None:
    assert client_ip(_request("unix:/run/gunicorn.sock", "203.0.113.7")) == "unix:/run/gunicorn.sock"
