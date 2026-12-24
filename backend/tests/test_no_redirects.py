"""ASVS B-09 (V15.3.2): las llamadas salientes de la IA y los avisos no siguen redirecciones.

Un servidor local responde 302 hacia otra ruta; si se siguiera, esa ruta recibiría la petición
con la llave del proveedor en los encabezados.
"""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from apps.ai import providers
from apps.notifications import channels


class _Redirects(BaseHTTPRequestHandler):
    hits: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        self.hits.append(self.path)
        if self.path.startswith("/destino"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data": [], "ok": true}')
            return
        self.send_response(302)
        self.send_header("Location", "/destino")
        self.end_headers()

    def log_message(self, *args: object) -> None:  # silencia la consola de pytest
        pass


@pytest.fixture
def server() -> Iterator[str]:
    _Redirects.hits = []
    httpd = HTTPServer(("127.0.0.1", 0), _Redirects)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_ai_does_not_follow_redirects(server: str) -> None:
    provider = providers.Provider("openai", f"{server}/v1", "modelo", "llave-secreta")
    with pytest.raises(providers.AiError, match="302"):
        providers.models(provider)
    assert _Redirects.hits == ["/v1/models"]


def test_channels_do_not_follow_redirects(server: str) -> None:
    with pytest.raises(channels.ChannelError, match="302"):
        channels._call(f"{server}/bot")
    assert _Redirects.hits == ["/bot"]
