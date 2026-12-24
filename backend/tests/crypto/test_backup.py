import io

import pytest

from apps.crypto import backup
from apps.crypto.envelope import CryptoError

FRASE = "frase-sintetica-de-prueba"  # nosec B105


def _roundtrip(data: bytes, frase: str = FRASE) -> bytes:
    key = backup.new_key(FRASE)
    encrypted = io.BytesIO()
    backup.encrypt_stream(io.BytesIO(data), encrypted, key)
    out = io.BytesIO()
    backup.decrypt_stream(io.BytesIO(encrypted.getvalue()), out, frase)
    return out.getvalue()


@pytest.mark.parametrize("size", [0, 10, backup.CHUNK, backup.CHUNK * 2 + 5])
def test_roundtrip_any_size(size: int) -> None:
    data = bytes(i % 251 for i in range(size))
    assert _roundtrip(data) == data


def test_server_key_does_not_contain_the_passphrase_or_private_key() -> None:
    key = backup.new_key(FRASE)
    assert FRASE.encode() not in key
    assert len(key) == backup.KEY_BYTES


def test_wrong_passphrase_fails() -> None:
    with pytest.raises(CryptoError):
        _roundtrip(b"datos", frase="otra-frase-equivocada")


def _encrypted(data: bytes) -> bytes:
    out = io.BytesIO()
    backup.encrypt_stream(io.BytesIO(data), out, backup.new_key(FRASE))
    return out.getvalue()


@pytest.mark.parametrize(
    "damage",
    [
        lambda d: d[:-1],  # truncado: el último trozo no llega completo
        lambda d: d[: backup.HEADER_BYTES + backup.SIG_BYTES + backup.CHUNK + 17],  # truncado en un trozo
        lambda d: d[:-5] + bytes([d[-5] ^ 1]) + d[-4:],  # un byte alterado
        lambda d: d + b"x",  # basura después del final
        lambda d: b"OTRA-COSA" + d[9:],  # no es un respaldo de Monali
    ],
)
def test_damaged_file_fails(damage: object) -> None:
    data = _encrypted(b"a" * (backup.CHUNK * 2))
    with pytest.raises(CryptoError):
        backup.decrypt_stream(io.BytesIO(damage(data)), io.BytesIO(), FRASE)  # type: ignore[operator]


# --- Revisión fases 1-3, BAJA-5: un respaldo no se puede fabricar con solo la llave pública ---


def test_backup_made_without_the_master_key_is_refused(settings: object) -> None:
    key = backup.new_key(FRASE)  # la pública está en claro en transfers.BackupKey
    forged = io.BytesIO()
    settings.MASTER_KEY = bytes(32)  # type: ignore[attr-defined]  # quien no tiene la llave maestra
    backup.encrypt_stream(io.BytesIO(b"base hecha a la medida"), forged, key)
    settings.MASTER_KEY = bytes(range(32))  # type: ignore[attr-defined]
    with pytest.raises(CryptoError) as exc:
        backup.decrypt_stream(io.BytesIO(forged.getvalue()), io.BytesIO(), FRASE)
    assert exc.value.code == "firma"


def test_unsigned_v1_backups_are_refused() -> None:
    data = _encrypted(b"datos")
    v1 = b"MONALI-RESPALDO\x01" + data[len(backup.MAGIC) :]
    with pytest.raises(CryptoError) as exc:
        backup.decrypt_stream(io.BytesIO(v1), io.BytesIO(), FRASE)
    assert exc.value.code == "version_desconocida"
