"""Canales de aviso (fase 10d): email, Telegram, WhatsApp Cloud API y wa.me.

Todos cumplen NotificationChannel. Son las únicas
conexiones de red de los avisos y van solo al servicio que configuró la organización (regla 7).
"""

import json
import re
import smtplib
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection
from django.core.validators import validate_email
from django.utils.translation import gettext as _

from apps.ai.services import is_local
from apps.core_country import get_country_pack


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # el 3xx sale como HTTPError (ASVS B-09)


# Con la subclase, build_opener no agrega el HTTPRedirectHandler que sigue redirecciones.
urlopen = build_opener(_NoRedirect).open


TIMEOUT = 10  # segundos; la prueba corre dentro de la petición
GRAPH = "https://graph.facebook.com/v23.0"


class ChannelError(Exception):
    """Configuración inválida o el servicio falló. El mensaje ya está traducido y se muestra."""


@dataclass(frozen=True)
class Message:
    text: str
    subject: str = ""
    # WhatsApp fuera de la ventana de 24 h solo acepta plantillas aprobadas por Meta.
    wa_template: str = ""
    wa_lang: str = "es_MX"
    wa_params: tuple[str, ...] = ()


@dataclass(frozen=True)
class Sent:
    provider_id: str = ""
    link: str = ""  # wa.me: el profesionista lo abre con un clic


class NotificationChannel(Protocol):
    kind: ClassVar[str]
    fields: ClassVar[tuple[str, ...]]  # lo que se captura en la interfaz
    secrets: ClassVar[frozenset[str]]  # de esos, cuáles nunca se devuelven

    def __init__(self, config: dict[str, Any]) -> None:
        """Revisa la forma de la configuración, sin red. ChannelError si no sirve."""

    def validate(self) -> None:
        """Comprueba con el servicio que las credenciales funcionan."""

    def send(self, to: str, message: Message) -> Sent: ...


def _call(url: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data, {"Content-Type": "application/json", **(headers or {})})  # noqa: S310  # nosec B310
    # `from None` en los raise: la URL (con el token de Telegram) no viaja en la cadena de excepciones al log.
    try:
        with urlopen(req, timeout=TIMEOUT) as resp:  # nosec B310  # siempre https fijo
            return json.loads(resp.read() or b"{}")
    except HTTPError as exc:
        try:
            info = json.loads(exc.read())
        except ValueError:
            info = {}
        # Telegram: description; Meta: error.message. Ninguno repite el token.
        detail = str(info.get("description") or info.get("error", {}).get("message") or "")[:200]
        raise ChannelError(
            _("El servicio respondió con un error (%(code)s): %(detail)s")
            % {"code": exc.code, "detail": detail}
        ) from None
    except (URLError, OSError, ValueError):
        raise ChannelError(_("No se pudo conectar con el servicio. Revisa la red.")) from None


def international(phone: str) -> str:
    """Solo dígitos, con lada de país. Con «+» se toma tal cual; sin él, es un número nacional."""
    digits = re.sub(r"\D", "", phone)
    if not digits:
        raise ChannelError(_("Falta el número de teléfono."))
    return digits if phone.strip().startswith("+") else get_country_pack().phone_prefix + digits


def _required(config: dict[str, Any], name: str) -> str:
    value = str(config.get(name) or "").strip()
    if not value:
        raise ChannelError(_("Falta el campo «%(campo)s».") % {"campo": name})
    return value


class Email:
    kind: ClassVar[str] = "email"
    fields: ClassVar[tuple[str, ...]] = ("host", "puerto", "usuario", "contrasena", "seguridad", "remitente")
    secrets: ClassVar[frozenset[str]] = frozenset({"contrasena"})
    backend = "django.core.mail.backends.smtp.EmailBackend"  # las pruebas lo cambian por locmem

    def __init__(self, config: dict[str, Any]) -> None:
        self.host = _required(config, "host")
        try:
            self.port = int(config.get("puerto") or 587)
        except ValueError:
            raise ChannelError(_("El puerto debe ser un número.")) from None
        self.security = config.get("seguridad") or "starttls"
        if self.security not in {"starttls", "ssl", "ninguna"}:
            raise ChannelError(_("La seguridad debe ser starttls, ssl o ninguna."))
        # ASVS B-19: en claro, la contraseña SMTP cruzaría internet. Misma regla que el http de la IA.
        if self.security == "ninguna" and not is_local(f"smtp://{self.host}"):
            raise ChannelError(_("Sin cifrado solo se permite un servidor de tu red local."))
        self.sender = _required(config, "remitente")
        try:
            validate_email(self.sender.rsplit("<", 1)[-1].rstrip(">"))
        except ValidationError:
            raise ChannelError(_("El remitente no es un correo válido.")) from None
        self.user = config.get("usuario") or ""
        self.password = config.get("contrasena") or ""

    def _connection(self) -> Any:
        return get_connection(
            self.backend,
            host=self.host,
            port=self.port,
            username=self.user,
            password=self.password,
            use_tls=self.security == "starttls",
            use_ssl=self.security == "ssl",
            timeout=TIMEOUT,
        )

    def _smtp(self, work: Any) -> Any:
        try:
            return work()
        except smtplib.SMTPAuthenticationError:
            raise ChannelError(_("El servidor de correo rechazó el usuario o la contraseña.")) from None
        except (smtplib.SMTPException, OSError):
            raise ChannelError(_("No se pudo conectar con el servidor de correo.")) from None

    def validate(self) -> None:
        def check() -> None:
            conn = self._connection()
            conn.open()
            conn.close()

        self._smtp(check)

    def send(self, to: str, message: Message) -> Sent:
        email = EmailMessage(message.subject, message.text, self.sender, [to], connection=self._connection())
        self._smtp(email.send)
        return Sent()


class Telegram:
    kind: ClassVar[str] = "telegram"
    fields: ClassVar[tuple[str, ...]] = ("token",)
    secrets: ClassVar[frozenset[str]] = frozenset({"token"})

    def __init__(self, config: dict[str, Any]) -> None:
        token = str(config.get("token") or "")
        if not re.fullmatch(r"\d+:[\w-]+", token):  # va en la ruta de la URL
            raise ChannelError(_("El token del bot no tiene la forma que da BotFather (123456:ABC…)."))
        self.base = f"https://api.telegram.org/bot{token}"

    def validate(self) -> None:
        self.bot_username()

    def bot_username(self) -> str:
        return str(_call(f"{self.base}/getMe")["result"]["username"])

    def send(self, to: str, message: Message) -> Sent:
        reply = _call(f"{self.base}/sendMessage", {"chat_id": to, "text": message.text})
        return Sent(provider_id=str(reply["result"]["message_id"]))

    def updates(self, offset: int) -> list[dict[str, Any]]:
        reply = _call(
            f"{self.base}/getUpdates", {"offset": offset, "timeout": 0, "allowed_updates": ["message"]}
        )
        result: list[dict[str, Any]] = reply["result"]
        return result


class WhatsApp:
    kind: ClassVar[str] = "whatsapp"
    fields: ClassVar[tuple[str, ...]] = ("phone_number_id", "token")
    secrets: ClassVar[frozenset[str]] = frozenset({"token"})

    def __init__(self, config: dict[str, Any]) -> None:
        number_id = str(config.get("phone_number_id") or "")
        if not number_id.isdigit():  # va en la ruta de la URL
            raise ChannelError(_("El identificador del número son solo dígitos (lo da Meta)."))
        self.url = f"{GRAPH}/{number_id}"
        self.headers = {"Authorization": f"Bearer {_required(config, 'token')}"}

    def validate(self) -> None:
        _call(self.url, headers=self.headers)

    def send(self, to: str, message: Message) -> Sent:
        body: dict[str, Any] = {"messaging_product": "whatsapp", "to": international(to)}
        if message.wa_template:
            params = [{"type": "text", "text": p} for p in message.wa_params]
            body |= {
                "type": "template",
                "template": {
                    "name": message.wa_template,
                    "language": {"code": message.wa_lang},
                    "components": [{"type": "body", "parameters": params}] if params else [],
                },
            }
        else:
            body |= {"type": "text", "text": {"body": message.text}}
        reply = _call(f"{self.url}/messages", body, self.headers)
        return Sent(provider_id=str(reply["messages"][0]["id"]))


class WaMe:
    """Gratis y sin cuenta: no envía nada, arma el link que el profesionista abre con un clic."""

    kind: ClassVar[str] = "wame"
    fields: ClassVar[tuple[str, ...]] = ()
    secrets: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, config: dict[str, Any]) -> None:
        pass

    def validate(self) -> None:
        pass

    def send(self, to: str, message: Message) -> Sent:
        return Sent(link=f"https://wa.me/{international(to)}?text={quote(message.text, safe='')}")


_ALL: tuple[type[NotificationChannel], ...] = (Email, Telegram, WhatsApp, WaMe)
CHANNELS: dict[str, type[NotificationChannel]] = {c.kind: c for c in _ALL}
