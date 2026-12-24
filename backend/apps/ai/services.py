"""Configuración de la IA de la organización (fase 13a). Apagada hasta que un admin la enciende."""

import ipaddress
import json
import shutil
from typing import Any
from urllib.parse import urlsplit

from django.utils.translation import gettext as _

from apps.ai import deid
from apps.ai.models import ProviderConfig
from apps.ai.providers import CLI_LOGIN, CLIS, KINDS, AiError, Provider
from apps.crypto.master import decrypt_server, encrypt_server
from apps.orgs.models import Organization

LOCAL_SUFFIXES = (".local", ".lan", ".internal", ".home.arpa")


def _context(org: Organization) -> str:
    return f"ia:{org.pk}"


def _row(org: Organization) -> ProviderConfig | None:
    row: ProviderConfig | None = ProviderConfig.unscoped.filter(organization=org).first()
    return row


def _data(row: ProviderConfig | None) -> dict[str, Any]:
    if row is None:
        return {}
    data: dict[str, Any] = json.loads(decrypt_server(bytes(row.config_env), _context(row.organization)))
    return data


def is_local(url: str) -> bool:
    """¿El proveedor vive en la red local? Loopback, IP privada, nombre sin punto (un servicio
    de Docker) o dominio de red local. Solo informa a la interfaz y decide si se acepta http."""
    host = (urlsplit(url).hostname or "").lower()
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost" or "." not in host or host.endswith(LOCAL_SUFFIXES)
    return ip.is_private or ip.is_loopback or ip.is_link_local


def validate_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise AiError(_("La dirección debe empezar con http:// o https://."))
    # En http la llave y el texto viajarían en claro por internet.
    if parts.scheme == "http" and not is_local(url):
        raise AiError(_("Fuera de tu red la dirección debe usar https://."))


def save(
    org: Organization,
    enabled: bool,
    kind: str,
    base_url: str,
    model: str,
    key: str,
    stt_url: str = "",
    stt_model: str = "",
    stt_key: str = "",
) -> None:
    """Una llave vacía conserva la guardada: la interfaz nunca la recibe para reenviarla.
    `stt_*`: el servicio de transcripción (fase 13e), compatible con /v1/audio/transcriptions."""
    if kind not in KINDS:
        raise AiError(_("Proveedor desconocido."))
    base_url, stt_url = base_url.strip(), stt_url.strip()
    cli = kind in CLIS  # plan de suscripción: sin dirección ni llave; la sesión vive en la CLI
    if cli:
        base_url, key = "", ""
    elif enabled or base_url:
        validate_url(base_url)
    if stt_url:
        validate_url(stt_url)
    if enabled and not cli and not model.strip():
        raise AiError(_("Falta el modelo."))
    # En modo estándar el servidor quita los datos identificables (Presidio); en E2E, el navegador.
    if enabled and org.encryption == Organization.Encryption.STANDARD and not deid.available():
        raise AiError(
            _(
                "Esta instalación no incluye la desidentificación. Usa la imagen con IA "
                "(construida con MONALI_IA=1) para encender la IA."
            )
        )
    data = _data(_row(org))
    data.update(
        base_url=base_url,
        modelo=model.strip(),
        transcripcion_url=stt_url,
        transcripcion_modelo=stt_model.strip(),
    )
    if key.strip():
        data["llave"] = key.strip()
    if stt_key.strip():
        data["transcripcion_llave"] = stt_key.strip()
    env = encrypt_server(json.dumps(data).encode(), _context(org))
    ProviderConfig.unscoped.update_or_create(
        organization=org, defaults={"enabled": enabled, "kind": kind, "config_env": env}
    )


def public_view(org: Organization) -> dict[str, Any]:
    row = _row(org)
    data = _data(row)
    url = data.get("base_url", "")
    return {
        "activo": bool(row and row.enabled),
        "proveedor": row.kind if row else "openai",
        "base_url": url,
        "modelo": data.get("modelo", ""),
        "llave_guardada": bool(data.get("llave")),
        "local": is_local(url),
        "transcripcion_url": data.get("transcripcion_url", ""),
        "transcripcion_modelo": data.get("transcripcion_modelo", ""),
        "transcripcion_llave_guardada": bool(data.get("transcripcion_llave")),
        "transcripcion_local": is_local(data.get("transcripcion_url", "")),
        "clis": {k: {"instalada": bool(shutil.which(b)), "login": CLI_LOGIN[k]} for k, b in CLIS.items()},
    }


def provider(org: Organization) -> Provider:
    """El proveedor activo. AiError si la IA está apagada: así falla cerrado cualquier función."""
    row = _row(org)
    if row is None or not row.enabled:
        raise AiError(
            _("La IA está apagada. Un administrador la activa en Configuración, Inteligencia artificial.")
        )
    data = _data(row)
    return Provider(kind=row.kind, base_url=data["base_url"], model=data["modelo"], key=data.get("llave", ""))


def stt_provider(org: Organization) -> Provider:
    """El servicio de transcripción. AiError si la IA está apagada o no hay transcripción."""
    provider(org)  # falla cerrado con la IA apagada
    data = _data(_row(org))
    if not (data.get("transcripcion_url") and data.get("transcripcion_modelo")):
        raise AiError(_("Falta configurar la transcripción en Configuración, Inteligencia artificial."))
    return Provider(
        kind="openai",
        base_url=data["transcripcion_url"],
        model=data["transcripcion_modelo"],
        key=data.get("transcripcion_llave", ""),
    )
