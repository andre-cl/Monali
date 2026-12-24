import json

import pytest

from apps.records.filetype import FileTypeError, check
from apps.records.filetype_vectors import PATH, build

VECTORS = json.loads(PATH.read_text())


def test_file_matches_the_generator() -> None:
    assert build() == VECTORS


@pytest.mark.parametrize("v", VECTORS, ids=lambda v: v["name"])
def test_vectors(v: dict[str, str | bool | None]) -> None:
    head = bytes.fromhex(str(v["head"]))
    audio = bool(v["audio"])
    if v["error"] is None:
        assert check(str(v["name"]), head, audio) == v["mime"]
    else:
        with pytest.raises(FileTypeError, match=str(v["error"])):
            check(str(v["name"]), head, audio)


def test_renamed_pdf_is_rejected() -> None:
    """Puerta de salida de la fase 3: un PDF renombrado como .jpg (y viceversa) se rechaza."""
    with pytest.raises(FileTypeError, match="extension_no_coincide"):
        check("radiografia.jpg", b"%PDF-1.4")
    with pytest.raises(FileTypeError, match="extension_no_coincide"):
        check("informe.pdf", b"\xff\xd8\xff\xdb")
