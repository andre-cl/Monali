"""IA por plan de suscripción: la CLI oficial de cada proveedor, sin herramientas.

El subproceso es falso: las pruebas nunca ejecutan una CLI real ni salen a internet."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from apps.ai.providers import CLIS, AiError, Provider, chat, models

SYSTEM, USER = "Eres útil.", "Resume: [NOMBRE_1] durmió mejor."


class FakeRun:
    """Hace las veces de subprocess.run y guarda con qué se llamó."""

    def __init__(
        self, stdout: str = "", code: int = 0, stderr: str = "", out_file: str | None = None
    ) -> None:
        self.stdout, self.code, self.stderr, self.out_file = stdout, code, stderr, out_file
        self.calls: list[dict[str, Any]] = []

    def __call__(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cwd = Path(kw["cwd"])
        self.calls.append({"argv": argv, "cwd_vacio": not any(cwd.iterdir()), **kw})
        if self.out_file is not None:  # codex escribe la respuesta en -o <archivo>
            Path(argv[argv.index("-o") + 1]).write_text(self.out_file)
        return subprocess.CompletedProcess(argv, self.code, self.stdout, self.stderr)


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> FakeRun:
    fake = FakeRun()
    monkeypatch.setattr("apps.ai.providers.subprocess.run", fake)
    monkeypatch.setattr("apps.ai.providers.shutil.which", lambda name: f"/opt/ia-cli/bin/{name}")
    monkeypatch.setenv("MONALI_MASTER_KEY", "no-debe-llegar-a-la-cli")
    return fake


SALIDAS = {
    "claude": {"stdout": json.dumps({"type": "result", "is_error": False, "result": "Durmió mejor."})},
    "codex": {"out_file": "Durmió mejor.\n"},
    "gemini": {"stdout": json.dumps({"session_id": "x", "response": "Durmió mejor."})},
    "copilot": {"stdout": "Durmió mejor.\n"},
}

# Lo que apaga las herramientas en cada CLI (verificado con --help de la versión fijada).
SIN_HERRAMIENTAS: dict[str, list[tuple[str, ...]]] = {
    "claude": [("--tools", ""), ("--strict-mcp-config",)],
    "codex": [("--disable", "shell_tool"), ("--disable", "web_search"), ("--sandbox", "read-only")],
    "gemini": [("--approval-mode", "plan"), ("--extensions", "none")],
    "copilot": [("--available-tools=",), ("--disable-builtin-mcps",)],
}


def _has(argv: list[str], seq: tuple[str, ...]) -> bool:
    """¿`seq` aparece seguida dentro de argv?"""
    return any(tuple(argv[i : i + len(seq)]) == seq for i in range(len(argv)))


@pytest.mark.parametrize("kind", list(CLIS))
def test_cli_chat_without_tools_nor_secrets(run: FakeRun, kind: str) -> None:
    for k, v in SALIDAS[kind].items():
        setattr(run, k, v)
    assert chat(Provider(kind, "", "modelo-x", ""), SYSTEM, USER) == "Durmió mejor."
    [call] = run.calls
    argv = call["argv"]
    assert argv[0] == f"/opt/ia-cli/bin/{CLIS[kind]}"
    assert all(_has(argv, seq) for seq in SIN_HERRAMIENTAS[kind]), argv
    assert "modelo-x" in argv
    # El texto clínico va por stdin: nunca en argv (se vería en `ps`).
    assert USER in call["input"] and all(USER not in a for a in argv)
    assert not any(k.startswith("MONALI_") for k in call["env"])
    assert set(call["env"]) <= {"PATH", "HOME", "LANG"}
    assert call["cwd_vacio"] and call.get("shell") is not True
    assert call["timeout"] > 0


def test_empty_model_uses_the_cli_default(run: FakeRun) -> None:
    run.stdout = SALIDAS["claude"]["stdout"]
    chat(Provider("claude", "", "", ""), SYSTEM, USER)
    assert "--model" not in run.calls[0]["argv"]


def test_missing_cli_is_a_readable_error(run: FakeRun, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("apps.ai.providers.shutil.which", lambda name: None)
    with pytest.raises(AiError, match="MONALI_IA_CLI=1"):
        chat(Provider("gemini", "", "", ""), SYSTEM, USER)
    assert run.calls == []


def test_failure_suggests_login_and_trims_output(run: FakeRun) -> None:
    run.code, run.stderr = 1, "Not logged in. " + "x" * 1000
    with pytest.raises(AiError) as exc:
        chat(Provider("codex", "", "", ""), SYSTEM, USER)
    assert "codex login --device-auth" in str(exc.value)
    assert "Not logged in." in str(exc.value) and len(str(exc.value)) < 600


def test_claude_error_flag_is_an_error(run: FakeRun) -> None:
    run.stdout = json.dumps({"is_error": True, "result": "Credit balance is too low"})
    with pytest.raises(AiError, match="Credit balance"):
        chat(Provider("claude", "", "", ""), SYSTEM, USER)


def test_timeout_and_bad_json(run: FakeRun, monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(argv: list[str], **kw: Any) -> None:
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    run.stdout = "no es json"
    with pytest.raises(AiError):
        chat(Provider("gemini", "", "", ""), SYSTEM, USER)
    monkeypatch.setattr("apps.ai.providers.subprocess.run", slow)
    with pytest.raises(AiError):
        chat(Provider("claude", "", "", ""), SYSTEM, USER)


def test_models_checks_the_session_with_a_tiny_prompt(run: FakeRun) -> None:
    run.stdout = "ok"
    assert models(Provider("copilot", "", "gpt-x", "")) == ["gpt-x"]
    assert models(Provider("copilot", "", "", "")) == ["copilot"]


def test_cli_env_keeps_home(run: FakeRun, monkeypatch: pytest.MonkeyPatch) -> None:
    """La sesión de cada CLI vive en $HOME (/data en la imagen): sin HOME no la encuentra."""
    monkeypatch.setenv("HOME", "/data")
    run.stdout = "ok"
    chat(Provider("copilot", "", "", ""), SYSTEM, USER)
    assert run.calls[0]["env"]["HOME"] == "/data" == os.environ["HOME"]
