"""Matriz única de permisos y los decoradores que toda vista debe declarar.

Cada vista usa exactamente uno: `public` (o `public_api`), `authenticated`, `verified` o `requires("accion")`.
El system check de apps/orgs/checks.py impide arrancar si alguna vista no declara ninguno.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _
from ninja.utils import check_csrf

from apps.accounts.otp import needs_second_factor
from apps.audit.services import record
from apps.orgs.models import Role

R = Role
ALL = frozenset(Role)

MATRIX: dict[str, frozenset[Role]] = {
    "org.ver": ALL,
    "org.editar": frozenset({R.ADMIN}),
    "miembros.ver": frozenset({R.ADMIN, R.SUPERVISOR, R.AUDITOR}),
    "miembros.invitar": frozenset({R.ADMIN}),
    "miembros.editar": frozenset({R.ADMIN}),
    "consultorios.ver": ALL,
    "consultorios.editar": frozenset({R.ADMIN}),
    "bitacora.ver": frozenset({R.ADMIN, R.AUDITOR}),
    # Capa A (administrativa): identificación y contacto de pacientes.
    "pacientes.ver": frozenset({R.ADMIN, R.TERAPEUTA, R.RECEPCIONISTA}),
    "pacientes.editar": frozenset({R.ADMIN, R.TERAPEUTA, R.RECEPCIONISTA}),
    "pacientes.archivar": frozenset({R.ADMIN, R.TERAPEUTA}),
    "pacientes.bloquear": frozenset({R.ADMIN}),  # solicitud ARCO de cancelación: irreversible
    # Capa B (clínica): además del rol, hace falta tener entrega de la llave del expediente.
    "expedientes.ver": frozenset({R.ADMIN, R.TERAPEUTA, R.SUPERVISOR}),
    "expedientes.editar": frozenset({R.ADMIN, R.TERAPEUTA, R.SUPERVISOR}),
    "expedientes.compartir": frozenset({R.ADMIN, R.TERAPEUTA}),
    "expedientes.reasignar": frozenset({R.ADMIN}),  # cambiar el responsable (política "clinic")
    "catalogos.ver": frozenset({R.ADMIN, R.TERAPEUTA, R.SUPERVISOR}),
    "plantillas.ver": frozenset({R.ADMIN, R.TERAPEUTA, R.SUPERVISOR}),
    "plantillas.editar": frozenset({R.ADMIN, R.TERAPEUTA}),  # las de la organización; nunca las incluidas
    "pruebas.ver": frozenset({R.ADMIN, R.TERAPEUTA, R.SUPERVISOR}),  # definiciones de pruebas psicológicas
    # Aplicar en sesión; el supervisor observa (fase 8b).
    "pruebas.aplicar": frozenset({R.ADMIN, R.TERAPEUTA}),
    # Agenda (capa A). El terapeuta solo agenda y ve lo suyo; de los demás, solo salas ocupadas.
    "agenda.ver": frozenset({R.ADMIN, R.TERAPEUTA, R.RECEPCIONISTA}),
    "agenda.editar": frozenset({R.ADMIN, R.TERAPEUTA, R.RECEPCIONISTA}),
    "agenda.configurar": frozenset({R.ADMIN}),  # tipos de cita
    "agenda.disponibilidad": frozenset({R.ADMIN, R.TERAPEUTA}),  # el terapeuta, solo la suya
    # Anticipos y pagos de una cita (fase 10f). Anular es solo del admin: el recibo no se borra.
    "pagos.ver": frozenset({R.ADMIN, R.TERAPEUTA, R.RECEPCIONISTA}),
    "pagos.registrar": frozenset({R.ADMIN, R.TERAPEUTA, R.RECEPCIONISTA}),
    "pagos.anular": frozenset({R.ADMIN}),
    # Finanzas (fase 11, capa A). El terapeuta solo lo suyo; el auditor solo lee.
    "finanzas.ver": frozenset({R.ADMIN, R.TERAPEUTA, R.AUDITOR}),
    "finanzas.gastos": frozenset({R.ADMIN, R.TERAPEUTA}),
    "finanzas.comparar": frozenset({R.ADMIN}),  # desglose por terapeuta; solo en multiusuario
    # Inicio (fase 11e): quien tenga al menos un subpanel; cada uno pide además su permiso.
    "panel.usar": frozenset({R.ADMIN, R.TERAPEUTA, R.RECEPCIONISTA, R.AUDITOR}),
    # Recibir la llave de organización y llaves de expediente: los roles con expedientes.ver.
    # Ni la recepcionista ni el auditor (revisión fases 1-3, MEDIA-3: no necesita leer notas).
    "clinica.llaves": frozenset({R.ADMIN, R.TERAPEUTA, R.SUPERVISOR}),
    # Respaldos de toda la instalación (hay una sola organización por instalación).
    "respaldos.gestionar": frozenset({R.ADMIN}),
    "avisos.configurar": frozenset({R.ADMIN}),  # credenciales de email, Telegram y WhatsApp
    # Exportar lo que uno ya puede leer (fase 12a). En multiusuario la aprueba otro admin (12b).
    "exportar": frozenset({R.ADMIN, R.TERAPEUTA}),
    "exportar.aprobar": frozenset({R.ADMIN}),
    # Importar un paquete Monali en una organización vacía (fase 12c).
    "importar": frozenset({R.ADMIN}),
    # Proveedor de IA de la organización (fase 13a). Apagada por defecto.
    "ia.configurar": frozenset({R.ADMIN}),
    # Usar la IA sobre un expediente (fase 13c): solo lee, así que los de expedientes.ver.
    "ia.usar": frozenset({R.ADMIN, R.TERAPEUTA, R.SUPERVISOR}),
}

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
ATTR = "_monali_permission"

F = TypeVar("F", bound=Callable[..., Any])


class DeniedError(PermissionDenied):
    def __init__(self, status: int, code: str, message: str, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.extra = extra or {}  # campos de más en la respuesta (p. ej. errores con línea)


def can(role: str, action: str) -> bool:
    return role in MATRIX[action]


def _guard(rule: str, check: Callable[[HttpRequest], None], csrf: bool = True) -> Callable[[F], F]:
    def decorator(view: F) -> F:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
            # Ninja exenta sus vistas del middleware CSRF; aquí se exige en todo método no seguro.
            if csrf and request.method not in SAFE_METHODS and check_csrf(request) is not None:
                raise DeniedError(403, "csrf", str(_("Falta el token CSRF o no es válido.")))
            check(request)
            return view(request, *args, **kwargs)

        setattr(wrapper, ATTR, rule)
        return wrapper  # type: ignore[return-value]

    return decorator


def _check_authenticated(request: HttpRequest) -> None:
    if not request.user.is_authenticated:
        raise DeniedError(401, "no_autenticado", str(_("Inicia sesión.")))


def _check_verified(request: HttpRequest) -> None:
    _check_authenticated(request)
    if needs_second_factor(request):
        raise DeniedError(403, "2fa_requerida", str(_("Falta verificar el segundo factor.")))


public = _guard("public", lambda request: None)
# La API pública de reservas (/api/public/v1): la llama el widget desde otro dominio,
# donde no hay cookie CSRF. No usa sesión ni cookies, así que CSRF no protegería nada.
public_api = _guard("public", lambda request: None, csrf=False)
authenticated = _guard("authenticated", _check_authenticated)
verified = _guard("verified", _check_verified)


def requires(action: str) -> Callable[[F], F]:
    if action not in MATRIX:  # falla al importar: una acción mal escrita impide arrancar
        raise KeyError(f"Acción '{action}' no está en MATRIX.")

    def check(request: HttpRequest) -> None:
        _check_verified(request)
        membership = getattr(request, "membership", None)
        if membership is None or not can(membership.role, action):
            record("permiso.denegado", request=request, data={"accion": action})
            raise DeniedError(403, "sin_permiso", str(_("No tienes permiso para esta acción.")))

    return _guard(f"requires:{action}", check)
