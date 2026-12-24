"""Los adaptadores de IA: la API compatible con OpenAI (Ollama, LM Studio, llama.cpp, vLLM,
OpenAI, OpenRouter) y la de Anthropic, y la CLI oficial de un plan de suscripción
(Claude, ChatGPT, Gemini, Copilot).

Solo texto de entrada y texto de salida: nunca se mandan herramientas (`tools`), así que el
modelo no puede actuar sobre nada; solo lee y responde (a las CLIs se les apagan con sus banderas).
Es una de las pocas conexiones de red permitidas (regla 7) y va solo a la dirección que configuró
la organización.
"""

import json
import os
import shutil
import subprocess  # nosec B404  # solo las CLIs fijas de CLIS, sin shell
import tempfile
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.utils.translation import gettext as _


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # el 3xx sale como HTTPError (ASVS B-09)


# Con la subclase, build_opener no agrega el HTTPRedirectHandler que sigue redirecciones.
urlopen = build_opener(_NoRedirect).open


CHAT_TIMEOUT = 120  # segundos; un modelo local en CPU tarda
LIST_TIMEOUT = 10
# shortcut: una sesión larga en CPU puede pasar de esto; con GPU (faster-whisper) o subiendo
# MONALI_WEB_TIMEOUT (gunicorn, 300 s) alcanza. Debe quedar abajo del de gunicorn.
TRANSCRIBE_TIMEOUT = 280
MAX_TOKENS = 2048
ANTHROPIC_VERSION = "2023-06-01"
# Planes de suscripción: tipo -> binario de la CLI oficial, sin modificar.
CLIS = {"claude": "claude", "codex": "codex", "gemini": "gemini", "copilot": "copilot"}
# Cómo inicia sesión el admin, dentro del contenedor: `docker compose exec monali <comando>`.
CLI_LOGIN = {
    "claude": "claude",
    "codex": "codex login --device-auth",
    "gemini": "gemini",
    "copilot": "copilot",
}
KINDS = ("openai", "anthropic", *CLIS)


class AiError(Exception):
    """La IA está apagada, mal configurada o el proveedor falló. El mensaje ya está traducido."""


@dataclass(frozen=True)
class Provider:
    kind: str
    base_url: str  # OpenAI: incluye /v1 (p. ej. http://localhost:11434/v1); Anthropic: sin /v1
    model: str
    key: str


def _call(
    url: str,
    headers: dict[str, str],
    timeout: float,
    body: dict[str, Any] | None = None,
    raw: tuple[bytes, str] | None = None,
) -> Any:
    """`raw`: un cuerpo ya armado y su Content-Type (el multipart del audio)."""
    data, content_type = raw or (json.dumps(body).encode() if body is not None else None, "application/json")
    req = Request(url, data, {"Content-Type": content_type, **headers})  # noqa: S310  # nosec B310
    # `from None`: la llave viaja en los encabezados y no debe llegar al log por la cadena de excepciones.
    try:
        # El esquema ya se validó al guardar (solo http y https): services.validate_url.
        with urlopen(req, timeout=timeout) as resp:  # nosec B310
            return json.loads(resp.read() or b"{}")
    except HTTPError as exc:
        try:
            info = json.loads(exc.read())
        except ValueError:
            info = {}
        error = info.get("error") if isinstance(info, dict) else None
        # OpenAI y Anthropic: error.message; Ollama: error como texto.
        detail = str(error.get("message", "") if isinstance(error, dict) else error or "")[:200]
        raise AiError(
            _("El proveedor de IA respondió con un error (%(code)s): %(detail)s")
            % {"code": exc.code, "detail": detail}
        ) from None
    except (URLError, OSError, ValueError):
        raise AiError(
            _("No se pudo conectar con el proveedor de IA. Revisa la dirección y la red.")
        ) from None


def _headers(p: Provider) -> dict[str, str]:
    if p.kind == "anthropic":
        return {"x-api-key": p.key, "anthropic-version": ANTHROPIC_VERSION}
    return {"Authorization": f"Bearer {p.key}"} if p.key else {}


def _root(p: Provider) -> str:
    base = p.base_url.rstrip("/")
    return f"{base}/v1" if p.kind == "anthropic" else base


def _bad_reply() -> AiError:
    return AiError(_("El proveedor de IA respondió algo inesperado."))


def _cli_argv(p: Provider, system: str, out: str) -> list[str]:
    """Banderas verificadas con --help de cada versión fijada en el Dockerfile. Todas apagan las
    herramientas: el modelo no puede leer archivos, ejecutar comandos ni navegar."""
    model = ["--model", p.model] if p.model else []
    if p.kind == "claude":
        return ["-p", "--output-format", "json", "--tools", "", "--strict-mcp-config",
                "--no-session-persistence", "--system-prompt", system, *model]  # fmt: skip
    if p.kind == "codex":
        return ["exec", "--disable", "shell_tool", "--disable", "web_search", "--sandbox", "read-only",
                "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                *(["-m", p.model] if p.model else []), "-o", out, "-"]  # fmt: skip
    if p.kind == "gemini":
        return ["-p", "", "--output-format", "json", "--skip-trust", "--approval-mode", "plan",
                "--extensions", "none", *model]  # fmt: skip
    return ["-p", "", "-s", "--available-tools=", "--disable-builtin-mcps", "--no-custom-instructions",
            "--no-ask-user", "--no-auto-update", *model]  # fmt: skip  # copilot


def _cli(p: Provider, system: str, user: str) -> str:
    binary = shutil.which(CLIS[p.kind])
    if binary is None:
        raise AiError(
            _("Esta instalación no incluye la CLI %(cli)s. Usa la imagen construida con MONALI_IA_CLI=1.")
            % {"cli": CLIS[p.kind]}
        )
    # El texto va por stdin (no se ve en `ps`). Solo claude acepta instrucciones de sistema aparte.
    prompt = user if p.kind == "claude" else f"{system}\n\n{user}"
    # Entorno mínimo: nada de MONALI_* (llave maestra, secretos). HOME guarda la sesión de la CLI.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    with tempfile.TemporaryDirectory(prefix="monali-ia-") as cwd:  # vacío: nada que leer
        out = os.path.join(cwd, "respuesta.txt")
        try:
            done = subprocess.run(  # noqa: S603  # nosec B603
                [binary, *_cli_argv(p, system, out)],
                input=prompt, capture_output=True, text=True, timeout=CHAT_TIMEOUT, cwd=cwd, env=env,
            )  # fmt: skip
        except (subprocess.TimeoutExpired, OSError):
            raise AiError(_("La CLI de IA no respondió a tiempo.")) from None
        if done.returncode != 0:
            detail = (done.stderr or done.stdout).strip()[:200]
            raise AiError(
                _(
                    "La CLI de IA falló. ¿Iniciaste sesión? Ejecuta: "
                    "docker compose exec monali %(cmd)s. %(detail)s"
                )
                % {"cmd": CLI_LOGIN[p.kind], "detail": detail}
            )
        try:
            if p.kind == "codex":
                with open(out, encoding="utf-8") as f:
                    return f.read().strip()
            if p.kind == "copilot":
                return done.stdout.strip()
            reply = json.loads(done.stdout)
            if reply.get("is_error"):  # claude: sin cuota, sesión vencida...
                raise AiError(
                    _("La CLI de IA falló: %(detail)s") % {"detail": str(reply.get("result"))[:200]}
                )
            return str(reply["result" if p.kind == "claude" else "response"])
        except (OSError, ValueError, KeyError, AttributeError):
            raise _bad_reply() from None


def chat(p: Provider, system: str, user: str) -> str:
    """Una sola pregunta, sin historial ni herramientas. Devuelve el texto de la respuesta."""
    if p.kind in CLIS:
        return _cli(p, system, user)
    if p.kind == "anthropic":
        body: dict[str, Any] = {
            "model": p.model,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        reply = _call(f"{_root(p)}/messages", _headers(p), CHAT_TIMEOUT, body)
        try:
            return "".join(part["text"] for part in reply["content"] if part.get("type") == "text")
        except (KeyError, TypeError):
            raise _bad_reply() from None
    body = {
        "model": p.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.2,
        "stream": False,
    }
    reply = _call(f"{_root(p)}/chat/completions", _headers(p), CHAT_TIMEOUT, body)
    try:
        return str(reply["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError):
        raise _bad_reply() from None


def models(p: Provider) -> list[str]:
    """Los modelos que ofrece el proveedor: comprueba dirección y llave sin gastar tokens.
    Una CLI no lista modelos: una pregunta mínima comprueba que la sesión sirve."""
    if p.kind in CLIS:
        chat(p, "Responde solo: ok", "ok")
        return [p.model or p.kind]
    reply = _call(f"{_root(p)}/models", _headers(p), LIST_TIMEOUT)
    try:
        return [str(m["id"]) for m in reply["data"]]
    except (KeyError, TypeError):
        raise _bad_reply() from None


def transcribe(p: Provider, audio: bytes, content_type: str) -> str:
    """POST /audio/transcriptions (whisper.cpp, faster-whisper, OpenAI). El audio solo pasa por
    memoria: el multipart se arma aquí y nada se escribe a disco."""
    boundary = uuid.uuid4().hex
    # Los servicios deciden el formato por la extensión: audio/x-wav -> sesion.wav (igual en transcribir.ts).
    ext = content_type.split("/")[-1].removeprefix("x-") if content_type.startswith("audio/") else "webm"
    fields = {"model": p.model, "language": "es", "response_format": "json"}
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, v in fields.items()
    ]
    file_head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="sesion.{ext}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    body = b"".join([*parts, file_head, audio, f"\r\n--{boundary}--\r\n".encode()])
    raw = (body, f"multipart/form-data; boundary={boundary}")
    reply = _call(f"{_root(p)}/audio/transcriptions", _headers(p), TRANSCRIBE_TIMEOUT, raw=raw)
    try:
        return str(reply["text"])
    except (KeyError, TypeError):
        raise _bad_reply() from None
