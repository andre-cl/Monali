import re
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
URL = re.compile(rb"(?:https?:)?//[a-z0-9.-]+\.[a-z]{2,}", re.IGNORECASE)
# Únicas URLs absolutas toleradas, porque el navegador nunca las descarga:
# - espacios de nombres XML de los SVG;
# - el enlace dentro de los mensajes de error minificados de React;
# - los enlaces a documentación en los avisos de consola de React Router, i18next, SimpleWebAuthn
#   y ProseMirror (editor de notas), el "repórtalo en GitHub" de los errores de marked y el
#   polyfill que sugiere el aviso de useSearchParams de React Router (IE 11);
# - "//i.test": una expresión regular de TipTap (`/^…:\/\//i.test(e)`), no una URL;
# - las fuentes por omisión de typst.ts (chunk del PDF): src/pdf/compilar.ts lo inicia con
#   `assets: false` y src/pdf/muestras.test.ts comprueba que compilar no hace ningún fetch.
# - la cita de la CIE-11 (un enlace que la persona abre) y las URIs de la OMS, que
#   identifican cada diagnóstico y nunca se descargan.
ALLOWED = (
    b"http://www.w3.org/",
    b"https://react.dev/",
    b"https://reactrouter.com",
    b"https://react.i18next.com",
    b"https://simplewebauthn.dev",
    b"https://prosemirror.net/docs/",
    b"https://github.com/markedjs/marked",
    b"https://github.com/ungap/url-search-params",
    b"//i.test",
    b"https://cdn.jsdelivr.net/gh/typst/typst-assets@",
    b"https://cdn.jsdelivr.net/gh/typst/typst-dev-assets@",
    b"https://icd.who.int/browse11",
    b"http://id.who.int/icd/",
)
SUFFIXES = {".html", ".js", ".mjs", ".css", ".ts", ".tsx", ".svg", ".json", ".webmanifest"}


def _files() -> list[Path]:
    roots = [FRONTEND / "index.html", FRONTEND / "src", FRONTEND / "public", FRONTEND / "dist"]
    found: list[Path] = []
    for root in roots:
        if root.is_file():
            found.append(root)
        elif root.is_dir():
            found += [p for p in root.rglob("*") if p.suffix in SUFFIXES]
    return found


def test_frontend_exists() -> None:
    assert (FRONTEND / "index.html").is_file()


@pytest.mark.parametrize("path", _files(), ids=lambda p: str(p.relative_to(FRONTEND)))
def test_no_external_resources(path: Path) -> None:
    content = path.read_bytes()
    external = [m.group(0) for m in URL.finditer(content) if not content[m.start() :].startswith(ALLOWED)]
    assert not external, f"{path} carga recursos externos: {external}"
