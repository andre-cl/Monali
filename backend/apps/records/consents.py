"""Consentimientos (fase 9b): firmados en sesión o en papel, inmutables, revocables una vez.

En sesión: el navegador llena la plantilla (variables con el nombre del paciente, que va cifrado),
cifra {texto, nombre, trazo} y manda el SHA-256 del texto. En papel: el escaneo ya se subió como
adjunto suelto y aquí solo se liga. Por link (fase 9c): un RemoteLink de la 8c con
plantilla de consentimiento; el paciente escribe su nombre y sella lo que firmó a la pública del
link. El servidor no ve ni el texto ni el nombre.
"""

import re
import uuid
from typing import Any

from django.db import IntegrityError, transaction
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Router, Schema

from apps.assessments.api import (
    THROTTLE,
    LinkBase,
    delete_link,
    new_link,
    pending_links,
    sealed_for,
    sealed_key_id,
    spend,
    usable,
)
from apps.assessments.services import disabled_for
from apps.audit.services import client_ip
from apps.audit.services import record as audit
from apps.crypto.keys import b64e
from apps.orgs.permissions import DeniedError, public, requires
from apps.records.api import _access, _decode, _envelope_key_id, _org, _writable_latest, router
from apps.records.models import Attachment, Consent
from apps.templates_engine.models import Template, TemplateVersion

public_router = Router(tags=["consentimientos por link"])  # /api/c: el paciente, sin sesión


class ConsentIn(Schema):
    tipo: Consent.Kind
    sobre: str
    plantilla_version: int | None = None  # en sesión
    texto_sha256: str = ""  # en sesión
    adjunto: uuid.UUID | None = None  # en papel


class ConsentLinkIn(LinkBase):
    plantilla_version: int


class RemoteConsentIn(Schema):
    uid: uuid.UUID
    sobre: str  # {texto, nombre, trazo} en sealed box a la pública del link
    texto_sha256: str


def _out(consent: Consent) -> dict[str, Any]:
    return {
        "uid": consent.uid,
        "tipo": consent.kind,
        "metodo": consent.method,
        "plantilla_version": consent.template_version_id,
        "texto_sha256": consent.text_sha256,
        "sobre": b64e(bytes(consent.env)),
        "adjunto": consent.attachment_uid,
        "autor": consent.author_id,
        "firmado": consent.signed_at,
        "revocado": consent.revoked_at,
        "ip": consent.ip,
        "user_agent": consent.user_agent,
    }


def _bad(message: str) -> DeniedError:
    return DeniedError(400, "consentimiento_invalido", message)


def _visible_version(request: HttpRequest, pk: int) -> TemplateVersion:
    version = (
        TemplateVersion.objects.filter(
            pk=pk, template__in=Template.visible_to(_org(request).pk, Template.Kind.CONSENTIMIENTO)
        )
        .select_related("template")
        .first()
    )
    if version is None:
        raise _bad(_("Esa plantilla de consentimiento no existe."))
    return version


def _check_hash(digest: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise _bad(_("Falta el hash del texto firmado."))


def _check_session(request: HttpRequest, body: ConsentIn) -> TemplateVersion:
    if body.plantilla_version is None:
        raise _bad(_("Falta la plantilla o el escaneo."))
    version = _visible_version(request, body.plantilla_version)
    if version.definition["tipo"] != body.tipo:
        raise _bad(_("La plantilla es de otro tipo de consentimiento."))
    _check_hash(body.texto_sha256)
    return version


@router.get("/{uid}/consentimientos")
@requires("expedientes.ver")
def list_consents(request: HttpRequest, uid: uuid.UUID) -> list[dict[str, Any]]:
    record, _latest = _access(request, uid)
    out = [_out(c) for c in Consent.objects.filter(record=record)]
    audit("consentimientos.ver", request=request, obj=record, data={"consentimientos": len(out)})
    return out


# --- Por link (fase 9c). Antes de POST /{uid}/consentimientos/{consent_uid}: si no, "links"
# caería en esa ruta. ---


def _link_out(link: Any) -> dict[str, Any]:
    definition = link.template_version.definition
    return {
        "uid": link.uid,
        "tipo": definition["tipo"],
        "nombre": definition["nombre"],
        "plantilla_version": link.template_version_id,
        "caduca": link.expires_at,
        "creado": link.created_at,
    }


def _active(request: HttpRequest) -> bool:
    return "consentimiento_remoto" not in disabled_for(request.membership)  # type: ignore[attr-defined]


@router.post("/{uid}/consentimientos/links")
@requires("expedientes.editar")
def create_link(request: HttpRequest, uid: uuid.UUID, body: ConsentLinkIn) -> dict[str, Any]:
    """Link de un solo uso para que el paciente firme desde su teléfono."""
    record, _latest = _access(request, uid)
    version = _visible_version(request, body.plantilla_version)
    if not _active(request):
        raise DeniedError(409, "desactivada", _("Los consentimientos por link están desactivados."))
    link, sent = new_link(
        request,
        record,
        version,
        body,
        path="c",
        action="consentimientos.link_crear",
        data={"tipo": version.definition["tipo"], "plantilla_version": version.pk},
    )
    return {**_link_out(link), **sent}


@router.get("/{uid}/consentimientos/links")
@requires("expedientes.editar")
def list_links(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    record, _latest = _access(request, uid)
    pending = pending_links(record, Template.Kind.CONSENTIMIENTO).select_related("template_version")
    return {"activa": _active(request), "links": [_link_out(x) for x in pending.order_by("created_at")]}


@router.delete("/{uid}/consentimientos/links/{link_uid}")
@requires("expedientes.editar")
def revoke_link(request: HttpRequest, uid: uuid.UUID, link_uid: uuid.UUID) -> dict[str, Any]:
    record, _latest = _access(request, uid)
    delete_link(request, record, link_uid, Template.Kind.CONSENTIMIENTO, "consentimientos.link_revocar")
    return {}


@public_router.get("/{token}", throttle=THROTTLE)
@public
def remote_page(request: HttpRequest, token: str) -> dict[str, Any]:
    """Lo que necesita el navegador del paciente: el texto, quién lo atiende y la pública del link.
    El nombre del paciente no: va cifrado; lo escribe él y con él se llena {{paciente}}."""
    link = usable(token, Template.Kind.CONSENTIMIENTO)
    audit(
        "consentimientos.link_abrir", organization_id=link.organization_id, obj=link.record, request=request
    )
    definition = link.template_version.definition
    return {
        "expediente": link.record.uid,
        "tipo": definition["tipo"],
        "nombre": definition["nombre"],
        "texto": definition["texto"],
        "profesionista": link.author.full_name,
        "cedula": link.author.cedula_para_documentos(),
        "llave_publica": b64e(bytes(link.public_key)),
        "key_id": sealed_key_id(link),
        "caduca": link.expires_at,
    }


@public_router.post("/{token}", throttle=THROTTLE)
@public
def remote_sign(request: HttpRequest, token: str, body: RemoteConsentIn) -> dict[str, Any]:
    """Guarda el consentimiento y gasta el link en la misma transacción: de dos envíos, uno gana."""
    link = usable(token, Template.Kind.CONSENTIMIENTO)
    data = sealed_for(link, body.sobre)
    _check_hash(body.texto_sha256)
    kind = link.template_version.definition["tipo"]
    with transaction.atomic():
        spend(link)
        try:
            with transaction.atomic():
                Consent.unscoped.create(
                    organization_id=link.organization_id,
                    uid=body.uid,
                    record=link.record,
                    kind=kind,
                    method=Consent.Method.LINK,
                    template_version=link.template_version,
                    text_sha256=body.texto_sha256,
                    env=data,
                    author_id=link.author_id,
                    ip=client_ip(request),
                    user_agent=request.headers.get("User-Agent", "")[:300],
                )
        except IntegrityError as exc:
            raise DeniedError(409, "consentimiento", _("Ese consentimiento ya existe.")) from exc
        audit(
            "consentimientos.firmar",
            request=request,
            organization_id=link.organization_id,
            obj=link.record,
            data={
                "consentimiento": str(body.uid),
                "tipo": kind,
                "metodo": Consent.Method.LINK,
                "plantilla_version": link.template_version_id,
                "texto_sha256": body.texto_sha256,
                "link": str(link.uid),
            },
        )
    return {}


@router.post("/{uid}/consentimientos/{consent_uid}")
@requires("expedientes.editar")
def sign(request: HttpRequest, uid: uuid.UUID, consent_uid: uuid.UUID, body: ConsentIn) -> dict[str, Any]:
    """Se guarda una vez y no cambia: no hay borrador."""
    record, _latest = _access(request, uid)
    data = _decode(body.sobre)
    key_id = _envelope_key_id(data)
    version = None
    if body.adjunto is None:
        version = _check_session(request, body)
    elif not Attachment.objects.filter(
        uid=body.adjunto, record=record, note=None, addendum=None, archived_at=None
    ).exists():
        # Solo un adjunto suelto y vigente: uno de nota (fase 9a) es de esa nota.
        raise _bad(_("Ese archivo no es de este expediente."))
    with transaction.atomic():
        _writable_latest(record, key_id)
        try:
            with transaction.atomic():
                consent = Consent.objects.create(
                    organization=_org(request),
                    uid=consent_uid,
                    record=record,
                    kind=body.tipo,
                    method=Consent.Method.SESION if version else Consent.Method.PAPEL,
                    template_version=version,
                    text_sha256=body.texto_sha256 if version else "",
                    env=data,
                    attachment_uid=body.adjunto,
                    author_id=request.user.pk,
                )
        except IntegrityError as exc:  # el mismo uid: no se reemplaza
            raise DeniedError(409, "consentimiento", _("Ese consentimiento ya existe.")) from exc
        audit(
            "consentimientos.firmar",
            request=request,
            obj=record,
            data={
                "consentimiento": str(consent_uid),
                "tipo": body.tipo,
                "metodo": consent.method,
                **({"plantilla_version": version.pk, "texto_sha256": body.texto_sha256} if version else {}),
                **({"adjunto": str(body.adjunto)} if body.adjunto else {}),
            },
        )
    return _out(consent)


@router.post("/{uid}/consentimientos/{consent_uid}/revocar")
@requires("expedientes.editar")
def revoke(request: HttpRequest, uid: uuid.UUID, consent_uid: uuid.UUID) -> dict[str, Any]:
    record, _latest = _access(request, uid)
    found = Consent.objects.filter(record=record, uid=consent_uid)
    if not found.exists():
        raise Http404
    # UPDATE condicionado: de dos revocaciones al mismo tiempo, una gana. El trigger solo deja esto.
    if not found.filter(revoked_at=None).update(revoked_at=timezone.now()):
        raise DeniedError(409, "revocado", _("Ese consentimiento ya estaba revocado."))
    audit("consentimientos.revocar", request=request, obj=record, data={"consentimiento": str(consent_uid)})
    return _out(found.get())
