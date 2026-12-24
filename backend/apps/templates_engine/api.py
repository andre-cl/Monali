"""/api/plantillas: incluidas y de la organización, versiones y predeterminada por persona.

`?tipo=consentimiento` trabaja con las plantillas de consentimiento (fase 9b); sin él, notas."""

from typing import Any, Literal

import yaml
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Router, Schema

from apps.audit.services import record
from apps.orgs.models import Membership
from apps.orgs.permissions import DeniedError, requires
from apps.templates_engine.models import Template, TemplateVersion
from apps.templates_engine.services import add_version
from apps.templates_engine.validation import CONSENT, NOTE, TemplateError, parse_template

router = Router(tags=["plantillas"])

Kind = Literal["nota", "consentimiento"]  # las pruebas tienen su propia API (apps/assessments)
_SCHEMA = {"nota": NOTE, "consentimiento": CONSENT}


class SourceIn(Schema):
    """YAML escrito a mano, o la definición que arma el constructor visual."""

    fuente: str | None = None
    definicion: dict[str, Any] | None = None


class TemplatePatch(Schema):
    archivada: bool


class DefaultIn(Schema):
    plantilla: int | None


def _org_id(request: HttpRequest) -> int:
    org_id: int = request.membership.organization_id  # type: ignore[attr-defined]
    return org_id


def _parse(source: str, tipo: Kind = "nota") -> dict[str, Any]:
    try:
        return parse_template(source, _SCHEMA[tipo])
    except TemplateError as exc:
        raise DeniedError(
            400,
            "plantilla",
            _("La plantilla tiene errores."),
            {"errores": [{"linea": e.line, "mensaje": e.message} for e in exc.errors]},
        ) from exc


def _source(body: SourceIn, tipo: Kind) -> tuple[str, dict[str, Any]]:
    """El YAML que se guarda (y se comparte) y su definición ya validada."""
    source = body.fuente
    if body.definicion is not None:
        source = yaml.safe_dump(body.definicion, allow_unicode=True, sort_keys=False, width=100)
    if source is None:
        raise DeniedError(400, "plantilla", _("Falta la plantilla."))
    return source, _parse(source, tipo)


def _template(
    request: HttpRequest, template_id: int, tipo: Kind = "nota", *, editable: bool = False
) -> Template:
    template = Template.visible_to(_org_id(request), tipo).filter(pk=template_id).first()
    if template is None:
        raise Http404
    if editable and template.builtin:
        raise DeniedError(403, "incluida", _("Las plantillas incluidas no se editan; crea una copia."))
    return template


def _version_out(version: TemplateVersion) -> dict[str, Any]:
    template = version.template
    return {
        "id": template.pk,
        "clave": template.key,
        "incluida": template.builtin,
        "archivada": template.archived_at is not None,
        "version": version.version,
        "version_id": version.pk,
        "fuente": version.source,
        "definicion": version.definition,
        "creada": version.created_at,
    }


def _latest(template: Template) -> TemplateVersion:
    version: TemplateVersion = template.versions.order_by("-version").first()  # type: ignore[assignment]
    return version  # toda plantilla nace con su versión 1 en la misma transacción


@router.get("")
@requires("plantillas.ver")
def list_templates(
    request: HttpRequest, archivadas: bool = False, tipo: Kind = "nota"
) -> list[dict[str, Any]]:
    default = request.membership.default_template_id  # type: ignore[attr-defined]
    if default is None:
        # Sin elección propia, la primera incluida: la nota nueva parte de la que aquí se ve marcada.
        default = (
            Template.visible_to(_org_id(request))
            .filter(organization__isnull=True, archived_at__isnull=True)
            .order_by("key")
            .values_list("pk", flat=True)
            .first()
        )
    templates = Template.visible_to(_org_id(request), tipo).filter(archived_at__isnull=not archivadas)
    out = []
    for template in templates.order_by("organization_id", "key"):
        latest = _latest(template)
        out.append(
            {
                "id": template.pk,
                "clave": template.key,
                "nombre": latest.definition["nombre"],
                "incluida": template.builtin,
                "version": latest.version,
                "predeterminada": template.pk == default,
            }
        )
    return out


@router.post("/validar")
@requires("plantillas.ver")
def validate(request: HttpRequest, body: SourceIn, tipo: Kind = "nota") -> dict[str, Any]:
    """Para el editor en vivo: valida sin guardar."""
    return {"definicion": _source(body, tipo)[1]}


@router.post("")
@requires("plantillas.editar")
def create_template(request: HttpRequest, body: SourceIn, tipo: Kind = "nota") -> dict[str, Any]:
    source, definition = _source(body, tipo)
    key, org_id = definition["clave"], _org_id(request)
    # La clave es única por organización entre todos los tipos (plantilla_clave_unica).
    if Template.objects.filter(Q(organization_id=org_id) | Q(organization__isnull=True), key=key).exists():
        raise DeniedError(409, "clave", _("Ya hay una plantilla con la clave '%(clave)s'.") % {"clave": key})
    try:
        with transaction.atomic():
            template = Template.objects.create(organization_id=org_id, key=key, kind=tipo)
            version = add_version(template, source, definition, request.user.pk)
    except IntegrityError as exc:  # otra petición la creó al mismo tiempo
        raise DeniedError(
            409, "clave", _("Ya hay una plantilla con la clave '%(clave)s'.") % {"clave": key}
        ) from exc
    record("plantillas.alta", request=request, obj=template, data={"clave": key})
    return _version_out(version)


@router.put("/predeterminada")
@requires("plantillas.ver")
def set_default(request: HttpRequest, body: DefaultIn) -> dict[str, Any]:
    template = None if body.plantilla is None else _template(request, body.plantilla)
    member: Membership = request.membership  # type: ignore[attr-defined]
    Membership.objects.filter(pk=member.pk).update(default_template=template)
    record("plantillas.predeterminada", request=request, data={"plantilla": body.plantilla})
    return {"plantilla": body.plantilla}


@router.get("/{template_id}")
@requires("plantillas.ver")
def get_template(request: HttpRequest, template_id: int, tipo: Kind = "nota") -> dict[str, Any]:
    return _version_out(_latest(_template(request, template_id, tipo)))


@router.get("/{template_id}/versiones/{version}")
@requires("plantillas.ver")
def get_version(request: HttpRequest, template_id: int, version: int, tipo: Kind = "nota") -> dict[str, Any]:
    found = _template(request, template_id, tipo).versions.filter(version=version).first()
    if found is None:
        raise Http404
    return _version_out(found)


@router.post("/{template_id}/versiones")
@requires("plantillas.editar")
def new_version(
    request: HttpRequest, template_id: int, body: SourceIn, tipo: Kind = "nota"
) -> dict[str, Any]:
    template = _template(request, template_id, tipo, editable=True)
    source, definition = _source(body, tipo)
    if definition["clave"] != template.key:
        raise DeniedError(400, "clave", _("La clave de una plantilla no cambia; crea otra plantilla."))
    with transaction.atomic():
        Template.objects.select_for_update().get(pk=template.pk)  # dos versiones a la vez: una espera
        version = add_version(template, source, definition, request.user.pk)
    record("plantillas.version", request=request, obj=template, data={"version": version.version})
    return _version_out(version)


@router.patch("/{template_id}")
@requires("plantillas.editar")
def archive(
    request: HttpRequest, template_id: int, body: TemplatePatch, tipo: Kind = "nota"
) -> dict[str, Any]:
    template = _template(request, template_id, tipo, editable=True)
    template.archived_at = timezone.now() if body.archivada else None
    template.save(update_fields=["archived_at"])
    record("plantillas.archivar", request=request, obj=template, data={"archivada": body.archivada})
    return _version_out(_latest(template))
