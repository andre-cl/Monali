"""API de Monali: una sola instancia de Ninja con un router por app. Docs en /api/docs (con sesión)."""

from collections.abc import Callable
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from ninja import NinjaAPI

from apps.accounts.api import router as auth_router
from apps.ai.api import router as ai_router
from apps.assessments.api import public_router as remote_router
from apps.assessments.api import router as assessments_router  # también agrega resultados a expedientes
from apps.audit.api import router as audit_router
from apps.crypto.api import router as crypto_router
from apps.dashboard.api import router as panel_router
from apps.finance.api import router as finance_router
from apps.notifications.api import router as notifications_router
from apps.orgs.api import router as org_router
from apps.orgs.api import setup_router
from apps.orgs.permissions import DeniedError
from apps.patients.api import router as patients_router
from apps.records.api import catalog_router
from apps.records.api import router as records_router
from apps.records.consents import public_router as consent_link_router  # y agrega los consentimientos
from apps.records.notes import dashboard_router  # también agrega notas y tareas al router de expedientes
from apps.scheduling.api import router as agenda_router
from apps.scheduling.api import today_router
from apps.scheduling.public import router as booking_router
from apps.templates_engine.api import router as templates_router
from apps.transfers.api import router as backups_router
from apps.transfers.csv_pacientes import router as csv_router
from apps.transfers.exports import router as exports_router
from apps.transfers.imports import router as imports_router


def _with_session(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """ASVS B-08: /api/docs y /api/openapi.json solo para quien tiene sesión; al resto, 404."""

    def wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if not request.user.is_authenticated:
            raise Http404
        return view(request, *args, **kwargs)

    return wrapped


api = NinjaAPI(title="Monali", version="1", urls_namespace="api", docs_decorator=_with_session)
api.add_router("/auth", auth_router)
api.add_router("/org", org_router)
api.add_router("/setup", setup_router)
api.add_router("/bitacora", audit_router)
api.add_router("/crypto", crypto_router)
api.add_router("/pacientes", patients_router)
api.add_router("/expedientes", records_router)
api.add_router("/catalogos", catalog_router)
api.add_router("/plantillas", templates_router)
api.add_router("/pruebas", assessments_router)
api.add_router("/p", remote_router)
api.add_router("/c", consent_link_router)
api.add_router("/tablero", dashboard_router)
api.add_router("/agenda", agenda_router)
api.add_router("/mi-dia", today_router)
api.add_router("/respaldos", backups_router)
api.add_router("/avisos", notifications_router)
api.add_router("/ia", ai_router)
api.add_router("/finanzas", finance_router)
api.add_router("/panel", panel_router)
api.add_router("/exportaciones", exports_router)
api.add_router("/importaciones/pacientes-csv", csv_router)
api.add_router("/importaciones", imports_router)

# La API pública de reservas va aparte: su /api/public/v1/openapi.json describe solo lo
# que ve internet, y es el que prueba Schemathesis y documenta el widget.
public_api = NinjaAPI(
    title="Monali: reservas",
    version="1",
    urls_namespace="public_api",
    description="Disponibilidad y solicitudes de cita de la página pública de reserva.",
)
public_api.add_router("", booking_router)


def _denied(target: NinjaAPI) -> None:
    @target.exception_handler(DeniedError)
    def denied(request: HttpRequest, exc: DeniedError) -> HttpResponse:
        return target.create_response(
            request, {"detail": exc.message, "code": exc.code, **exc.extra}, status=exc.status
        )


_denied(api)
_denied(public_api)
