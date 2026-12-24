"""Puerta de salida de la fase 7a sobre los PDF de muestra.

Los genera el navegador... o casi: `frontend/src/pdf/muestras.test.ts` corre el mismo .wasm de
Typst con las mismas plantillas y fuentes, y los deja en frontend/pdf-muestras/.
`make test` corre esa prueba antes que pytest.

- Ninguna página termina con un título (un título siempre va pegado a su contenido).
- Regresión visual: las primeras páginas se comparan con imágenes de referencia.
- La leyenda «Basado en Monali» (AGPL 7(b), NOTICE) está en el pie de cada página, también con
  el logo de la organización (fase 12e).
  `make pdf-referencias` las vuelve a generar cuando un cambio en la plantilla es a propósito.
"""

import os
from pathlib import Path
from typing import Any

import pdfplumber
import pytest
from PIL import Image, ImageChops

# Monali Lite arma los mismos PDF con las mismas plantillas: `make lite-pdf` revisa aquí los suyos.
MUESTRAS = Path(
    os.environ.get("MONALI_PDF_MUESTRAS") or Path(__file__).resolve().parents[3] / "frontend" / "pdf-muestras"
)
REFERENCIAS = Path(__file__).resolve().parent / "referencias"
RECIBOS = ["recibo", "recibo-anulado", "recibo-tarjeta", "recibo-en"]
TIPOS = ["nota", "expediente", "resumen", *RECIBOS]
PAGINAS_VISUALES = 3  # suficientes para ver encabezado, ficha, secciones y notas
RESOLUCION = 50
# pdfium rasteriza igual en cada corrida; el margen cubre diferencias de antialiasing entre equipos.
TOLERANCIA = 0.002
# Márgenes de la plantilla (monali.typ): 2.9 cm arriba y 2.6 cm abajo, en puntos.
ARRIBA, ABAJO = 2.9 / 2.54 * 72, 2.6 / 2.54 * 72


def _pdf(tipo: str) -> Path:
    path = MUESTRAS / f"{tipo}.pdf"
    if not path.exists():
        message = f"Falta {path}: corre `npm --prefix frontend test -- src/pdf` primero."
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    return path


def _ultima_linea(page: Any) -> list[dict[str, Any]]:
    """Los caracteres de la última línea del cuerpo (sin encabezado ni pie)."""
    body = [
        c for c in page.chars if c["text"].strip() and c["top"] > ARRIBA and c["bottom"] < page.height - ABAJO
    ]
    if not body:
        return []
    bottom = max(c["bottom"] for c in body)
    return [c for c in body if abs(c["bottom"] - bottom) < 2]


def _es_titulo(linea: list[dict[str, Any]]) -> bool:
    # Títulos 1 a 3 usan Fraunces; los de campo, anexo y Markdown (4 a 6), negritas o cursiva solas.
    fuentes = {c["fontname"].split("+")[-1] for c in linea}
    return all("Fraunces" in f for f in fuentes) or all(f.endswith(("-Bold", "-Italic")) for f in fuentes)


@pytest.mark.parametrize("tipo", TIPOS)
def test_no_page_ends_with_a_heading(tipo: str) -> None:
    with pdfplumber.open(_pdf(tipo)) as pdf:
        for number, page in enumerate(pdf.pages[:-1], start=1):
            linea = _ultima_linea(page)
            texto = "".join(c["text"] for c in linea)
            assert linea and not _es_titulo(linea), f"{tipo}: la página {number} termina con «{texto}»"


def test_samples_span_many_pages() -> None:
    """Sin páginas de sobra la prueba de saltos no prueba nada."""
    with pdfplumber.open(_pdf("expediente")) as pdf:
        assert len(pdf.pages) >= 10


@pytest.mark.parametrize("tipo", [*TIPOS, "marca"])
def test_every_page_carries_the_attribution(tipo: str) -> None:
    with pdfplumber.open(_pdf(tipo)) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            pie = page.crop((0, page.height - ABAJO, page.width, page.height)).extract_text()
            leyenda = "Based on Monali" if tipo == "recibo-en" else "Basado en Monali"
            assert leyenda in pie, f"{tipo}: la página {number} no trae la leyenda"


def test_logo_goes_in_the_header() -> None:
    with pdfplumber.open(_pdf("marca")) as pdf:
        assert all(img["bottom"] < ARRIBA for img in pdf.pages[0].images) and pdf.pages[0].images


def _paginas(tipo: str) -> list[Image.Image]:
    with pdfplumber.open(_pdf(tipo)) as pdf:
        return [p.to_image(resolution=RESOLUCION).original.convert("L") for p in pdf.pages[:PAGINAS_VISUALES]]


@pytest.mark.parametrize("tipo", TIPOS)
def test_pages_match_reference_images(tipo: str) -> None:
    paginas = _paginas(tipo)
    if os.environ.get("MONALI_PDF_REFERENCIAS"):
        REFERENCIAS.mkdir(exist_ok=True)
        for old in REFERENCIAS.glob(f"{tipo}-[0-9].png"):
            old.unlink()
        for number, image in enumerate(paginas, start=1):
            image.save(REFERENCIAS / f"{tipo}-{number}.png", optimize=True)
    referencias = sorted(REFERENCIAS.glob(f"{tipo}-[0-9].png"))
    assert len(referencias) == len(paginas), f"{tipo}: faltan referencias; corre `make pdf-referencias`"
    for number, (image, path) in enumerate(zip(paginas, referencias, strict=True), start=1):
        reference = Image.open(path).convert("L")
        assert image.size == reference.size, f"{tipo} p. {number}: cambió el tamaño de página"
        diff = ImageChops.difference(image, reference).point(lambda v: 255 if v > 40 else 0)
        changed = diff.histogram()[255] / (image.width * image.height)
        assert changed <= TOLERANCIA, f"{tipo} p. {number}: {changed:.2%} de píxeles distintos"
