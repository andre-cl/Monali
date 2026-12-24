"""Genera spec/filetype-vectors.json: `uv run python -m apps.records.filetype_vectors`."""

import json
from pathlib import Path

from apps.records.filetype import FileTypeError, check

PATH = Path(__file__).resolve().parents[3] / "spec" / "filetype-vectors.json"
PDF, JPEG, PNG = (
    b"%PDF-1.7\n%\xe2\xe3",
    b"\xff\xd8\xff\xe0\x00\x10JFIF",
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
)
CASES = [
    ("informe.pdf", PDF),
    ("foto.JPG", JPEG),
    ("foto.jpeg", JPEG),
    ("dibujo.png", PNG),
    ("informe.jpg", PDF),  # PDF renombrado como .jpg
    ("foto.pdf", JPEG),  # y viceversa
    ("dibujo.jpg", PNG),
    ("con-preambulo.pdf", b"\x00\x00basura\n%PDF-1.4"),  # válido: "%PDF-" en el primer KB
    ("con-preambulo.jpg", b"\x00\x00basura\n%PDF-1.4"),
    ("programa.pdf", b"MZ\x90\x00"),  # ejecutable con extensión de PDF
    ("vacio.pdf", b""),
    ("texto.txt", b"hola"),
]
# Audio de la sesión (fase 13f): solo con audio=True; un documento no pasa como audio ni al revés.
WEBM, MP4 = b"\x1aE\xdf\xa3\x9fB\x86\x81", b"\x00\x00\x00\x1cftypM4A "
AUDIO_CASES = [
    ("sesion.webm", WEBM),
    ("sesion.ogg", b"OggS\x00\x02"),
    ("sesion.mp3", b"ID3\x04\x00"),
    ("sesion.wav", b"RIFF\x24\x00\x00\x00WAVEfmt "),
    ("sesion.m4a", MP4),
    ("video.avi", b"RIFF\x24\x00\x00\x00AVI LIST"),  # RIFF que no es WAVE
    ("sesion.mp3", WEBM),  # extensión que no coincide
    ("informe.pdf", b"%PDF-1.7\n"),  # un documento no es audio
]


def build() -> list[dict[str, str | bool | None]]:
    out = []
    cases = [(n, h, False) for n, h in CASES] + [(n, h, True) for n, h in AUDIO_CASES]
    cases.append(("sesion.webm", WEBM, False))  # el audio no entra por el botón de adjuntos
    for name, head, audio in cases:
        try:
            result: dict[str, str | None] = {"mime": check(name, head, audio), "error": None}
        except FileTypeError as exc:
            result = {"mime": None, "error": str(exc)}
        out.append({"name": name, "head": head.hex(), "audio": audio, **result})
    return out


if __name__ == "__main__":
    PATH.write_text(json.dumps(build(), indent=2) + "\n")
    print(f"Escrito {PATH}")
