"""Organización activa por petición y el manager que filtra por ella.

Todo modelo con datos hereda de OrgScopedModel. `Modelo.objects` solo ve la organización
activa y falla si no hay ninguna (falla cerrado). `Modelo.unscoped` ve todo y es solo
para comandos de administración y para el middleware que decide la organización activa.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, ClassVar, TypeVar

from django.db import models

_active_org: ContextVar[int | None] = ContextVar("monali_active_org", default=None)

M = TypeVar("M", bound=models.Model)


class NoActiveOrganizationError(RuntimeError):
    pass


@contextmanager
def activate(org_id: int | None) -> Iterator[None]:
    token = _active_org.set(org_id)
    try:
        yield
    finally:
        _active_org.reset(token)


class OrgScopedManager(models.Manager[M]):
    def get_queryset(self) -> models.QuerySet[M]:
        org_id = _active_org.get()
        if org_id is None:
            raise NoActiveOrganizationError(f"{self.model.__name__}.objects sin organización activa.")
        return super().get_queryset().filter(organization_id=org_id)


class OrgScopedModel(models.Model):
    organization = models.ForeignKey("orgs.Organization", on_delete=models.PROTECT, related_name="+")

    objects: ClassVar[OrgScopedManager[Any]] = OrgScopedManager()
    unscoped: ClassVar[models.Manager[Any]] = models.Manager()

    class Meta:
        abstract = True
