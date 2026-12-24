"""Cadena de suministro (fase 14e): imágenes fijadas por digest, SBOM y firma de lo publicado."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
# Imágenes que terminan en la instalación: la de Monali y las de sus compose.
FROM = re.compile(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", re.MULTILINE)
COPY_FROM = re.compile(r"COPY\s+--from=(\S+/\S+)")
IMAGE = re.compile(r"^\s*image:\s*(\S+)", re.MULTILINE)


def _base_images() -> list[str]:
    dockerfile = (REPO / "Dockerfile").read_text()
    images = FROM.findall(dockerfile) + COPY_FROM.findall(dockerfile)
    for compose in [*REPO.glob("docker-compose*.yml"), *REPO.glob("deploy/*.yml")]:
        images += IMAGE.findall(compose.read_text())
    # Las etapas internas (`AS frontend`) y la imagen propia (`${MONALI_IMAGE…}`) no se fijan.
    stages = re.findall(r"\bAS\s+(\S+)", dockerfile)
    return [img for img in images if img not in stages and not img.startswith("${MONALI_IMAGE")]


def test_third_party_images_are_pinned_by_digest() -> None:
    images = _base_images()
    assert images, "no se encontró ninguna imagen: ¿cambió el Dockerfile o los compose?"
    sin_digest = [img for img in images if not re.search(r":[^@]+@sha256:[0-9a-f]{64}$", img)]
    assert sin_digest == []


def test_ci_generates_sbom() -> None:
    ci = (WORKFLOWS / "ci.yml").read_text()
    assert "anchore/sbom-action@" in ci
    assert "spdx-json" in ci


def test_release_only_on_v1_or_by_hand_and_signs() -> None:
    release = (WORKFLOWS / "release.yml").read_text()
    on = release.split("\non:", 1)[1].split("\npermissions:", 1)[0]
    # Nada sale a GHCR ni a Rekor (registro público) antes de la v1.0.
    assert "workflow_dispatch" in on
    assert re.findall(r"""['"]?(v\d[^'"\s]*)['"]?""", on) == ["v1.*"]
    assert "id-token: write" in release
    assert "cosign sign" in release
    assert "cosign attest" in release and "spdxjson" in release
    # Las acciones se fijan por SHA, igual que en ci.yml.
    usos = re.findall(r"uses:\s*(\S+)", release)
    assert usos and all(re.search(r"@[0-9a-f]{40}$", u) for u in usos)
