from collections.abc import Callable
from typing import Any

from django.http import HttpRequest, HttpResponse

from apps.orgs.models import Membership
from apps.orgs.scope import activate


def membership_for(user: Any) -> Membership | None:
    # shortcut: toma la primera membresía; agregar selector de organización al activar multiinstancia.
    # El logo (hasta 256 KB) solo lo lee GET /api/org/logo; no viaja en cada petición.
    found = Membership.unscoped.select_related("organization").defer("organization__logo")
    return found.filter(user=user).order_by("id").first()


class ActiveOrgMiddleware:
    """Pone en `request.membership` la membresía activa y activa su organización."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        membership = membership_for(request.user) if request.user.is_authenticated else None
        request.membership = membership  # type: ignore[attr-defined]
        with activate(membership.organization_id if membership else None):
            return self.get_response(request)
