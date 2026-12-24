"""La SPA vive en frontend/dist (WHITENOISE_ROOT). WhiteNoise sirve sus archivos; cualquier
otra ruta de página (/pacientes/5, /agenda) recibe index.html y React Router decide."""

from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpRequest
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_safe

from apps.orgs.models import Organization
from apps.orgs.permissions import public
from config.csp import policy


# Permiso: público a propósito. Es la página vacía de la app; los datos piden sesión en /api.
@public
@never_cache
@require_safe
def spa(request: HttpRequest, path: str = "") -> FileResponse:
    index = Path(settings.WHITENOISE_ROOT) / "index.html"
    if not index.is_file():
        raise Http404
    return FileResponse(index.open("rb"), content_type="text/html; charset=utf-8")


# Permiso: público a propósito. Es la misma página vacía; además, el navegador deja incrustarla
# solo en los dominios que la organización autorizó (fase 10c).
@public
@never_cache
@require_safe
@xframe_options_exempt
def booking(request: HttpRequest, slug: str) -> FileResponse:
    response = spa(request)
    org = Organization.objects.filter(booking_slug=slug).exclude(booking_slug="").first()
    # Sin escapar: _origins (apps/orgs/api.py) solo guarda esquema://host[:puerto].
    ancestors = " ".join(org.booking_origins) if org else ""
    response["Content-Security-Policy"] = policy().replace(
        "frame-ancestors 'none'", f"frame-ancestors {ancestors or "'none'"}"
    )
    return response
