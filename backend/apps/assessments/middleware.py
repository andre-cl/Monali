"""Por la dirección pública (MONALI_URL_PUBLICA) solo se ve la página del paciente.

Quien publica Monali con un túnel (Cloudflare Tunnel, Tailscale Funnel) casi nunca filtra rutas;
sin esto el inicio de sesión y la API del expediente quedarían en internet. Desde la red local,
o con otro host, todo sigue igual.
"""

import re
from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.http.request import split_domain_port

# Lo que cargan RemotePage.tsx, RemoteConsentPage.tsx y BookingPage.tsx: la SPA en /p/<token>
# (prueba), /c/<token> (consentimiento), /r/<dirección> (reserva, fase 10a) y /r/<dirección>/cita
# (su cita con folio, fase 10b), su API, el token CSRF del POST y el build.
PATIENT_PATHS = re.compile(
    r"^/([pc]/[^/]+|r/[^/]+(/cita)?|api/[pc]/[^/]+|api/public/v1/.+|api/auth/csrf|assets/.+|favicon\.svg)$"
)


class PublicHostMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        public = settings.PUBLIC_HOST
        host = split_domain_port(request.get_host())[0]
        if public and host == public and not PATIENT_PATHS.match(request.path):
            return HttpResponseNotFound()
        return self.get_response(request)
