from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils.translation import gettext as _

# Holgura sobre el adjunto más grande: campos del formulario multipart y su delimitador.
_SLACK = 1024 * 1024


class UploadSizeLimitMiddleware:
    """Rechaza (413) un cuerpo más grande que el adjunto permitido ANTES de leerlo.

    Django guardaría primero todo el archivo en /tmp y recién después la vista vería su
    tamaño: cualquiera con sesión podría llenar el disco. Django solo lee CONTENT_LENGTH bytes,
    así que revisar ese encabezado basta."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        # El audio a transcribir (fase 13e) y el que se guarda como adjunto (13f, `?audio=1`)
        # tienen su propio límite. Leer la query no toca el cuerpo.
        audio = request.path.endswith("/transcribir") or request.GET.get("audio") in ("1", "true")
        mb = settings.TRANSCRIPCION_MAX_MB if audio else settings.ADJUNTO_MAX_MB
        if length > mb * 1024 * 1024 + _SLACK:
            text = _("El audio pasa de %(mb)s MB.") if audio else _("El adjunto pasa de %(mb)s MB.")
            message = text % {"mb": mb}
            return JsonResponse({"detail": message, "code": "tamano"}, status=413)
        return self.get_response(request)
