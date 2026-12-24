"""X-Forwarded-Proto solo de los proxies de confianza, como ya pasa con la IP.

Sin MONALI_PROXIES_CONFIABLES no se toca: quien tiene su propio proxy sin configurarlo caería en
un bucle de redirección a HTTPS. Con la lista puesta, un cliente que llega directo no puede
marcar su petición como HTTPS.
"""

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from apps.audit.services import trusted_proxy


class ForwardedProtoMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if settings.PROXIES_CONFIABLES and not trusted_proxy(request.META.get("REMOTE_ADDR", "")):
            request.META.pop("HTTP_X_FORWARDED_PROTO", None)
        return self.get_response(request)
