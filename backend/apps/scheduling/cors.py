"""CORS de la API pública de reservas, por organización (fase 10b).

Cada organización elige en qué dominios se incrusta su reserva (Organization.booking_origins),
así que la lista vive en la base y no en settings. Sin credenciales: la API no usa cookies.
"""

import re
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers

from apps.orgs.models import Organization

PUBLIC_API = re.compile(r"^/api/public/v1/([^/]+)")


def _allowed(request: HttpRequest) -> str:
    """El Origin, si la organización de la URL lo autorizó; si no, ""."""
    origin = request.headers.get("Origin", "")
    match = PUBLIC_API.match(request.path)
    if not origin or not match:
        return ""
    org = Organization.objects.filter(booking_slug=match[1]).exclude(booking_slug="").first()
    return origin if org and origin.lower() in org.booking_origins else ""


class PublicCorsMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not PUBLIC_API.match(request.path):
            return self.get_response(request)
        origin = _allowed(request)
        if request.method == "OPTIONS" and "Access-Control-Request-Method" in request.headers:
            response = HttpResponse(status=204 if origin else 403)
            if origin:
                response["Access-Control-Allow-Methods"] = "GET, POST"
                response["Access-Control-Allow-Headers"] = "Content-Type"
                response["Access-Control-Max-Age"] = "600"
        else:
            response = self.get_response(request)
        if origin:
            response["Access-Control-Allow-Origin"] = origin
        patch_vary_headers(response, ["Origin"])
        return response
