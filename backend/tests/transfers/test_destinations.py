import datetime as dt
from pathlib import Path
from typing import Any
from unittest import mock

import boto3
import paramiko
import pytest
from botocore.stub import ANY, Stubber
from django.test import override_settings

from apps.transfers import destinations as d


def test_no_destination_configured() -> None:
    with override_settings(RESPALDO_DESTINO=""):
        assert d.destination() is None


def test_folder_roundtrip(tmp_path: Path) -> None:
    with override_settings(RESPALDO_DESTINO=f"file://{tmp_path}/respaldos"):
        dest = d.destination()
    assert isinstance(dest, d.Folder)
    assert dest.list() == []  # la carpeta aún no existe
    src = tmp_path / "a"
    src.write_bytes(b"datos")
    dest.put(src, "monali-1.monali-respaldo")
    (tmp_path / "respaldos" / "otro.txt").write_text("no es respaldo")
    [entry] = dest.list()
    assert (entry.nombre, entry.tamano) == ("monali-1.monali-respaldo", 5)
    dest.get("monali-1.monali-respaldo", tmp_path / "b")
    assert (tmp_path / "b").read_bytes() == b"datos"
    dest.delete("monali-1.monali-respaldo")
    assert dest.list() == []


def test_describe_hides_password() -> None:
    with override_settings(RESPALDO_DESTINO="sftp://ana:secreta@nas.local:2222/respaldos"):
        assert d.describe() == "sftp://ana@nas.local:2222/respaldos"
    with override_settings(RESPALDO_DESTINO=""):
        assert d.describe() == ""


def test_s3(tmp_path: Path) -> None:
    client = boto3.client("s3", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="y")  # nosec B106
    with (
        override_settings(RESPALDO_DESTINO="s3://cubeta/monali/"),
        mock.patch.object(boto3, "client", return_value=client),
    ):
        dest = d.destination()
    assert isinstance(dest, d.S3)
    when = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
    src = tmp_path / "a"
    src.write_bytes(b"datos")
    with Stubber(client) as stub:
        stub.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": "monali/r1.monali-respaldo", "Size": 5, "LastModified": when}]},
            {"Bucket": "cubeta", "Prefix": "monali/"},
        )
        stub.add_response(
            "put_object",
            {},
            {"Bucket": "cubeta", "Key": "monali/r2.monali-respaldo", "Body": ANY, "ChecksumAlgorithm": ANY},
        )
        stub.add_response("delete_object", {}, {"Bucket": "cubeta", "Key": "monali/r1.monali-respaldo"})
        assert dest.list() == [d.Entry("r1.monali-respaldo", 5, when)]
        dest.put(src, "r2.monali-respaldo")
        dest.delete("r1.monali-respaldo")
        stub.assert_no_pending_responses()


def _sftp(
    tmp_path: Path, url: str = "sftp://ana:se%2Fcreta@nas.local:2222/respaldos"
) -> tuple[d.Sftp, Any, Any]:
    known = tmp_path / "known_hosts"
    known.write_text("")
    with override_settings(
        RESPALDO_DESTINO=url, RESPALDO_SFTP_KNOWN_HOSTS=str(known), RESPALDO_SFTP_KEY_FILE=None
    ):
        dest = d.destination()
    assert isinstance(dest, d.Sftp)
    ssh = mock.MagicMock()
    sftp = ssh.open_sftp.return_value
    return dest, ssh, sftp


def test_sftp_rejects_unknown_hosts_and_never_uses_agent(tmp_path: Path) -> None:
    dest, ssh, sftp = _sftp(tmp_path)
    attr = paramiko.SFTPAttributes()
    attr.filename, attr.st_size, attr.st_mtime = "r1.monali-respaldo", 7, 1_700_000_000
    sftp.listdir_attr.return_value = [attr]
    with mock.patch.object(paramiko, "SSHClient", return_value=ssh):
        assert dest.list() == [
            d.Entry("r1.monali-respaldo", 7, dt.datetime.fromtimestamp(1_700_000_000, dt.UTC))
        ]
        dest.put(tmp_path / "a", "r2.monali-respaldo")
        dest.get("r1.monali-respaldo", tmp_path / "b")
        dest.delete("r1.monali-respaldo")
    policy = ssh.set_missing_host_key_policy.call_args.args[0]
    assert isinstance(policy, paramiko.RejectPolicy)
    ssh.load_host_keys.assert_called_with(str(tmp_path / "known_hosts"))
    assert ssh.connect.call_args.kwargs == {
        "port": 2222,
        "username": "ana",
        "password": "se/creta",
        "key_filename": None,
        "look_for_keys": False,
        "allow_agent": False,
    }
    sftp.put.assert_called_with(str(tmp_path / "a"), "/respaldos/r2.monali-respaldo")
    sftp.get.assert_called_with("/respaldos/r1.monali-respaldo", str(tmp_path / "b"))
    sftp.remove.assert_called_with("/respaldos/r1.monali-respaldo")
    assert ssh.close.call_count == 4


def test_sftp_missing_folder_is_empty(tmp_path: Path) -> None:
    dest, ssh, sftp = _sftp(tmp_path, "sftp://ana@nas.local/respaldos")
    sftp.listdir_attr.side_effect = FileNotFoundError
    with mock.patch.object(paramiko, "SSHClient", return_value=ssh):
        assert dest.list() == []
    assert ssh.connect.call_args.kwargs["port"] == 22


@pytest.mark.parametrize("name", ["../x.monali-respaldo", "a/b.monali-respaldo", "x.txt", ""])
def test_rejects_unsafe_names(tmp_path: Path, name: str) -> None:
    with override_settings(RESPALDO_DESTINO=f"file://{tmp_path}"):
        dest = d.destination()
    assert dest is not None
    with pytest.raises(ValueError):
        dest.get(name, tmp_path / "x")
