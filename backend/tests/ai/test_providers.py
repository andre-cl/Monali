"""Los dos adaptadores: API compatible con OpenAI y Anthropic. Sin herramientas."""

import pytest

from apps.ai.providers import AiError, Provider, chat, models
from tests.notifications.conftest import FakeAPI, http_error

OPENAI = Provider(kind="openai", base_url="http://localhost:11434/v1", model="llama3.1", key="")
ANTHROPIC = Provider(
    kind="anthropic", base_url="https://api.anthropic.com", model="claude-haiku-5-5", key="sk-ant-x"
)


def test_openai_chat(api: FakeAPI) -> None:
    api.replies["/v1/chat/completions"] = {"choices": [{"message": {"content": "Hola."}}]}
    assert chat(OPENAI, "Eres útil.", "Saluda.") == "Hola."
    [(method, url, body, headers)] = api.calls
    assert (method, url) == ("POST", "http://localhost:11434/v1/chat/completions")
    assert body["model"] == "llama3.1"
    assert body["messages"] == [
        {"role": "system", "content": "Eres útil."},
        {"role": "user", "content": "Saluda."},
    ]
    assert "tools" not in body and body["stream"] is False
    assert "Authorization" not in headers  # Ollama sin llave


def test_openai_sends_bearer_key(api: FakeAPI) -> None:
    api.replies["/chat/completions"] = {"choices": [{"message": {"content": "ok"}}]}
    chat(Provider("openai", "https://openrouter.ai/api/v1", "m", "sk-or"), "s", "u")
    assert api.calls[0][3]["Authorization"] == "Bearer sk-or"


def test_anthropic_chat(api: FakeAPI) -> None:
    api.replies["/v1/messages"] = {
        "content": [{"type": "text", "text": "Hola"}, {"type": "text", "text": "."}]
    }
    assert chat(ANTHROPIC, "Eres útil.", "Saluda.") == "Hola."
    [(method, url, body, headers)] = api.calls
    assert (method, url) == ("POST", "https://api.anthropic.com/v1/messages")
    assert body["system"] == "Eres útil."
    assert body["messages"] == [{"role": "user", "content": "Saluda."}]
    assert "tools" not in body and body["max_tokens"] > 0
    assert headers["X-api-key"] == "sk-ant-x"
    assert headers["Anthropic-version"] == "2023-06-01"


def test_lists_models_of_both(api: FakeAPI) -> None:
    api.replies["/v1/models"] = {"data": [{"id": "a"}, {"id": "b"}]}
    assert models(OPENAI) == ["a", "b"]
    assert models(ANTHROPIC) == ["a", "b"]
    assert api.calls[1][1] == "https://api.anthropic.com/v1/models"


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"error": {"message": "invalid x-api-key"}}, "invalid x-api-key"),
        ({"error": "model not found"}, "model not found"),
    ],
)
def test_provider_errors_are_readable(api: FakeAPI, body: dict[str, object], detail: str) -> None:
    api.replies["/chat/completions"] = http_error(401, body)
    with pytest.raises(AiError, match=detail):
        chat(OPENAI, "s", "u")


def test_unexpected_reply_is_an_error(api: FakeAPI) -> None:
    api.replies["/chat/completions"] = {"nada": 1}
    with pytest.raises(AiError):
        chat(OPENAI, "s", "u")


def test_network_error(api: FakeAPI) -> None:
    api.replies["/chat/completions"] = OSError("sin red")
    with pytest.raises(AiError):
        chat(OPENAI, "s", "u")
