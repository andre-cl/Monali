import base64
from pathlib import Path

import pytest
from django.conf import settings

from apps.crypto.envelope import CryptoError, key_id
from apps.crypto.master import decrypt_server, encrypt_server, server_key_id
from config.env import Env, read_master_key


def test_server_encryption_roundtrip_and_context() -> None:
    data = encrypt_server(b"secreto", "totp:1")
    assert key_id(data) == server_key_id() and server_key_id().startswith("server:")
    assert decrypt_server(data, "totp:1") == b"secreto"
    with pytest.raises(CryptoError):
        decrypt_server(data, "totp:2")


def _b64(key: bytes) -> str:
    return base64.urlsafe_b64encode(key).rstrip(b"=").decode()


def test_reads_key_from_variable_or_file(tmp_path: Path) -> None:
    key = bytes(range(32))
    assert read_master_key(Env({"MONALI_MASTER_KEY": _b64(key)})) == key
    path = tmp_path / "master_key"
    path.write_text(_b64(key) + "\n")
    assert read_master_key(Env({"MONALI_MASTER_KEY_FILE": str(path)})) == key


def test_dev_generates_the_default_file_once(tmp_path: Path) -> None:
    path = tmp_path / "master_key"
    first = read_master_key(Env({}), generate_at=path)
    assert first is not None and len(first) == 32
    assert path.stat().st_mode & 0o777 == 0o600
    assert read_master_key(Env({}), generate_at=path) == first


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        ({}, "MONALI_MASTER_KEY: falta"),
        ({"MONALI_MASTER_KEY": "corta"}, "32 bytes"),
        ({"MONALI_MASTER_KEY": "***"}, "32 bytes"),
        ({"MONALI_MASTER_KEY_FILE": "/no/existe"}, "no se pudo leer"),
    ],
)
def test_invalid_or_missing_key_is_reported(environ: dict[str, str], message: str) -> None:
    env = Env(environ)
    assert read_master_key(env) is None
    with pytest.raises(Exception, match=message):
        env.validate()


def test_test_settings_have_a_key() -> None:
    assert len(settings.MASTER_KEY) == 32
