from django.urls import path, re_path

from config.api import api, public_api
from config.spa import booking, spa
from config.views import health

urlpatterns = [
    path("health", health, name="health"),
    path("api/public/v1/", public_api.urls),  # antes que api/: es más específica
    path("api/", api.urls),
    # La página de reservas, con sus propios dominios para incrustarla (fase 10c).
    re_path(r"^r/(?P<slug>[^/.]+)(?:/cita)?/?$", booking, name="booking"),
    # Rutas de página sin punto (no archivos) y fuera de /api: la SPA.
    re_path(r"^(?!api/)(?P<path>[^.]*)$", spa, name="spa"),
]
