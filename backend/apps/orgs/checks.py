"""System check: una vista sin permiso declarado impide arrancar (migrate, runserver, check)."""

from collections.abc import Iterable
from typing import Any

from django.core import checks
from django.urls import URLPattern, URLResolver, get_resolver
from ninja import NinjaAPI

from apps.orgs.permissions import ATTR


def undeclared_views(apis: list[NinjaAPI], patterns: Iterable[URLPattern | URLResolver]) -> list[str]:
    missing = [
        f"{api.urls_namespace}:{op.view_func.__module__}.{op.view_func.__name__}"
        for api in apis
        for bound in api._get_bound_routers()
        for path_view in bound.path_operations.values()
        for op in path_view.operations
        if not hasattr(op.view_func, ATTR)
    ]

    def walk(items: Iterable[URLPattern | URLResolver]) -> None:
        for item in items:
            if isinstance(item, URLResolver):
                # Las vistas de Ninja se revisan arriba; su /docs y openapi.json son públicos y sin datos.
                if item.namespace not in {api.urls_namespace for api in apis}:
                    walk(item.url_patterns)
            elif not hasattr(item.callback, ATTR):
                missing.append(str(item.pattern))

    walk(patterns)
    return missing


@checks.register(checks.Tags.security)
def check_views_declare_permission(app_configs: Any, **kwargs: Any) -> list[checks.CheckMessage]:
    from config.api import api, public_api

    return [
        checks.Error(f"La vista {name} no declara permiso.", id="monali.E001")
        for name in undeclared_views([api, public_api], get_resolver().url_patterns)
    ]
