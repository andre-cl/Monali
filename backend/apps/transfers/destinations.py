"""Destinos de respaldo: carpeta, S3 (boto3) o SFTP (paramiko), elegidos por
MONALI_RESPALDO_DESTINO. Los tres tienen la misma forma: list, put, get y delete por nombre.

Son las únicas conexiones de red de los respaldos y van solo al destino configurado.
"""

import datetime as dt
import re
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

import boto3
import paramiko
from django.conf import settings

SUFFIX = ".monali-respaldo"
_NAME = re.compile(r"[\w.-]+" + re.escape(SUFFIX))


class Entry(NamedTuple):
    nombre: str
    tamano: int
    fecha: dt.datetime


def _check(name: str) -> str:
    # El nombre llega de la interfaz: nada de rutas ni archivos que no sean respaldos.
    if not _NAME.fullmatch(name):
        raise ValueError(f"nombre de respaldo no válido: {name!r}")
    return name


class Folder:
    def __init__(self, root: str) -> None:
        self.root = Path(root)

    def list(self) -> list[Entry]:
        if not self.root.is_dir():
            return []
        return [
            Entry(p.name, p.stat().st_size, dt.datetime.fromtimestamp(p.stat().st_mtime, dt.UTC))
            for p in self.root.iterdir()
            if _NAME.fullmatch(p.name)
        ]

    def put(self, path: Path, name: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, self.root / _check(name))

    def get(self, name: str, path: Path) -> None:
        shutil.copyfile(self.root / _check(name), path)

    def delete(self, name: str) -> None:
        (self.root / _check(name)).unlink()


class S3:
    def __init__(self, bucket: str, prefix: str) -> None:
        # Credenciales: las variables estándar AWS_ACCESS_KEY_ID y AWS_SECRET_ACCESS_KEY.
        self.client = boto3.client("s3", endpoint_url=settings.RESPALDO_S3_ENDPOINT)
        self.bucket, self.prefix = bucket, prefix

    def list(self) -> list[Entry]:
        found = []
        for page in self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=self.prefix
        ):
            for obj in page.get("Contents", []):
                name = obj["Key"][len(self.prefix) :]
                if _NAME.fullmatch(name):
                    found.append(Entry(name, obj["Size"], obj["LastModified"]))
        return found

    def put(self, path: Path, name: str) -> None:
        self.client.upload_file(str(path), self.bucket, self.prefix + _check(name))

    def get(self, name: str, path: Path) -> None:
        self.client.download_file(self.bucket, self.prefix + _check(name), str(path))

    def delete(self, name: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self.prefix + _check(name))


class Sftp:
    def __init__(self, url: str) -> None:
        parts = urlsplit(url)
        self.host, self.port = parts.hostname or "", parts.port or 22
        self.user = unquote(parts.username or "")
        self.password = unquote(parts.password) if parts.password else None
        self.dir = parts.path.rstrip("/") or "."
        self.known_hosts, self.key_file = settings.RESPALDO_SFTP_KNOWN_HOSTS, settings.RESPALDO_SFTP_KEY_FILE

    @contextmanager
    def _open(self) -> Iterator[paramiko.SFTPClient]:
        ssh = paramiko.SSHClient()
        # Solo servidores cuya huella está en known_hosts: nunca aceptar una desconocida.
        ssh.load_host_keys(self.known_hosts)
        ssh.set_missing_host_key_policy(paramiko.RejectPolicy())
        try:
            ssh.connect(
                self.host,
                port=self.port,
                username=self.user,
                password=self.password,
                key_filename=self.key_file,
                look_for_keys=False,
                allow_agent=False,
            )
            yield ssh.open_sftp()
        finally:
            ssh.close()

    def list(self) -> list[Entry]:
        with self._open() as sftp:
            try:
                attrs = sftp.listdir_attr(self.dir)
            except FileNotFoundError:
                return []
        return [
            Entry(a.filename, a.st_size or 0, dt.datetime.fromtimestamp(a.st_mtime or 0, dt.UTC))
            for a in attrs
            if _NAME.fullmatch(a.filename)
        ]

    def put(self, path: Path, name: str) -> None:
        with self._open() as sftp:
            sftp.put(str(path), f"{self.dir}/{_check(name)}")

    def get(self, name: str, path: Path) -> None:
        with self._open() as sftp:
            sftp.get(f"{self.dir}/{_check(name)}", str(path))

    def delete(self, name: str) -> None:
        with self._open() as sftp:
            sftp.remove(f"{self.dir}/{_check(name)}")


Destination = Folder | S3 | Sftp


def destination() -> Destination | None:
    url = settings.RESPALDO_DESTINO
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme == "file":
        return Folder(unquote(parts.path))
    if parts.scheme == "s3":
        return S3(parts.netloc, parts.path.lstrip("/"))
    return Sftp(url)  # settings ya validó que el esquema es file, s3 o sftp


def describe() -> str:
    """El destino para mostrar en pantalla, sin contraseña."""
    url: str = settings.RESPALDO_DESTINO
    if not url:
        return ""
    parts = urlsplit(url)
    netloc = parts.netloc.rsplit("@", 1)[-1]
    if parts.username:
        netloc = f"{parts.username}@{netloc}"
    return parts._replace(netloc=netloc).geturl()
