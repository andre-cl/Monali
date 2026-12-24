"""Content-Security-Policy y Permissions-Policy para todas las respuestas (Django 5.2 aún no la
trae), y no-store en la API interna.

Las llaves del navegador viven en memoria: un XSS las leería. La CSP es la red de seguridad.
'wasm-unsafe-eval' lo piden libsodium y Typst (WebAssembly); nada de 'unsafe-inline' en scripts.
"""

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' 'wasm-unsafe-eval'",
        # Estilos en línea: React Aria y CodeMirror los aplican. Un estilo inyectado no ejecuta
        # código; lo que importa (scripts) sigue sin 'unsafe-inline'.
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        # El audio guardado se reproduce desde un Blob descifrado en memoria (fase 13g).
        "media-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)


# Solo la transcripción (fase 13e) graba; lo demás que el navegador ofrece queda apagado.
PERMISSIONS = "camera=(), geolocation=(), microphone=(self), payment=(), usb=()"


def policy() -> str:
    """POLICY más, si hay IA local para el navegador (fase 13d), su connect-src."""
    if not settings.IA_NAVEGADOR:
        return POLICY
    return f"{POLICY}; connect-src 'self' {' '.join(settings.IA_NAVEGADOR)}"


class ContentSecurityPolicyMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        response.setdefault("Content-Security-Policy", policy())
        response.setdefault("Permissions-Policy", PERMISSIONS)
        # ASVS B-04: la API interna lleva datos de pacientes; la pública de reservas no.
        if request.path.startswith("/api/") and not request.path.startswith("/api/public/"):
            response.setdefault("Cache-Control", "no-store")
        return response
