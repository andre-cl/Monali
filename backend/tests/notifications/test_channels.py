import smtplib
import urllib.error
from unittest import mock

import pytest
from django.core import mail

from apps.notifications.channels import ChannelError, Email, Message, Telegram, WaMe, WhatsApp
from tests.notifications.conftest import TOKEN, FakeAPI, http_error

pytestmark = pytest.mark.django_db  # el prefijo telefónico sale del paquete de país de la organización

SMTP = {
    "host": "smtp.ejemplo.mx",
    "puerto": "587",
    "usuario": "avisos@ejemplo.mx",
    "contrasena": "smtp-secreto",
    "seguridad": "starttls",
    "remitente": "Consultorio <avisos@ejemplo.mx>",
}


def test_telegram_validates_and_sends(api: FakeAPI) -> None:
    api.replies = {
        "/getMe": {"ok": True, "result": {"username": "consultorio_bot"}},
        "/sendMessage": {"ok": True, "result": {"message_id": 7}},
    }
    channel = Telegram({"token": TOKEN})
    channel.validate()
    assert channel.bot_username() == "consultorio_bot"
    assert channel.send("555", Message(text="Hola")).provider_id == "7"
    method, url, body, _ = api.calls[-1]
    assert (method, url, body) == (
        "POST",
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        {"chat_id": "555", "text": "Hola"},
    )


@pytest.mark.parametrize("token", ["", "sin-dos-puntos", "123:abc/../getMe", "123:abc?x=1"])
def test_telegram_rejects_malformed_tokens(token: str) -> None:
    # El token va en la ruta de la URL: nada que la cambie.
    with pytest.raises(ChannelError):
        Telegram({"token": token})


def test_http_errors_are_explained_without_leaking_the_token(api: FakeAPI) -> None:
    api.replies = {"/getMe": http_error(401, {"ok": False, "description": "Unauthorized"})}
    with pytest.raises(ChannelError) as exc:
        Telegram({"token": TOKEN}).validate()
    assert TOKEN not in str(exc.value)
    assert "Unauthorized" in str(exc.value)
    assert exc.value.__suppress_context__  # la URL con el token no va al log en la cadena de excepciones


def test_network_failure_is_a_channel_error(api: FakeAPI) -> None:
    api.replies = {"/getMe": urllib.error.URLError("sin red")}
    with pytest.raises(ChannelError):
        Telegram({"token": TOKEN}).validate()


def test_whatsapp_sends_a_meta_template(api: FakeAPI) -> None:
    api.replies = {
        "/1234567890": {"id": "1234567890"},
        "/1234567890/messages": {"messages": [{"id": "wamid.X"}]},
    }
    channel = WhatsApp({"phone_number_id": "1234567890", "token": "EAAG-secreto"})
    channel.validate()
    sent = channel.send(
        "55 1234 5678", Message(text="", wa_template="recordatorio", wa_lang="es_MX", wa_params=("Ana",))
    )
    assert sent.provider_id == "wamid.X"
    method, url, body, headers = api.calls[-1]
    assert method == "POST" and url.startswith("https://graph.facebook.com/")
    assert headers["Authorization"] == "Bearer EAAG-secreto"
    assert body == {
        "messaging_product": "whatsapp",
        "to": "525512345678",
        "type": "template",
        "template": {
            "name": "recordatorio",
            "language": {"code": "es_MX"},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": "Ana"}]}],
        },
    }


def test_whatsapp_rejects_a_bad_phone_number_id() -> None:
    with pytest.raises(ChannelError):
        WhatsApp({"phone_number_id": "12/../me", "token": "x"})


def test_wame_builds_a_link_without_credentials() -> None:
    channel = WaMe({})
    channel.validate()
    assert channel.send("+1 555 010 0199", Message(text="Hola, ¿confirmas?")).link == (
        "https://wa.me/15550100199?text=Hola%2C%20%C2%BFconfirmas%3F"
    )
    assert channel.send("(55) 1234-5678", Message(text="x")).link == "https://wa.me/525512345678?text=x"
    with pytest.raises(ChannelError):
        channel.send("sin número", Message(text="x"))


def test_email_sends_with_the_configured_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Email, "backend", "django.core.mail.backends.locmem.EmailBackend")
    Email(SMTP).send("paciente@ejemplo.mx", Message(text="Hola", subject="Tu cita"))
    [sent] = mail.outbox
    assert (sent.from_email, sent.to, sent.subject, sent.body) == (
        SMTP["remitente"],
        ["paciente@ejemplo.mx"],
        "Tu cita",
        "Hola",
    )


def test_email_validate_explains_smtp_errors() -> None:
    with (
        mock.patch("smtplib.SMTP", side_effect=smtplib.SMTPAuthenticationError(535, b"bad")),
        pytest.raises(ChannelError) as exc,
    ):
        Email(SMTP).validate()
    assert "smtp-secreto" not in str(exc.value)


@pytest.mark.parametrize(
    "change", [{"puerto": "abc"}, {"seguridad": "otra"}, {"host": ""}, {"remitente": "no-es-correo"}]
)
def test_email_rejects_bad_settings(change: dict[str, str]) -> None:
    with pytest.raises(ChannelError):
        Email({**SMTP, **change})


@pytest.mark.parametrize("host", ["smtp.ejemplo.mx", "8.8.8.8"])
def test_email_without_tls_only_inside_the_local_network(host: str) -> None:
    """ASVS B-19: sin cifrado, la contraseña y los avisos viajarían en claro por internet."""
    with pytest.raises(ChannelError, match="red local"):
        Email({**SMTP, "host": host, "seguridad": "ninguna"})


@pytest.mark.parametrize("host", ["mailpit", "192.168.1.5", "localhost", "correo.lan"])
def test_email_without_tls_is_fine_on_the_local_network(host: str) -> None:
    assert Email({**SMTP, "host": host, "seguridad": "ninguna"}).security == "ninguna"
