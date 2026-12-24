"""Actualización probada: cada versión etiquetada se actualiza a este código en SQLite y PostgreSQL."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_make_upgrade_test_runs_both_databases() -> None:
    makefile = (REPO / "Makefile").read_text()
    target = makefile.split("\nupgrade-test:", 1)[1].split("\n\n", 1)[0]
    assert "scripts/upgrade-test.sh sqlite" in target
    assert "scripts/upgrade-test.sh postgres" in target


def test_script_reads_every_tag_instead_of_a_fixed_list() -> None:
    script = (REPO / "scripts" / "upgrade-test.sh").read_text()
    assert "tag -l 'v*'" in script
    assert not re.search(r"v\d+\.\d+\.\d+", script), "nada de versiones fijas: la próxima debe entrar sola"
    # Después de migrar con el código actual se revisa que los datos sigan abriendo.
    for step in ("migrate --check", "monali_verify_audit", "verificar_actualizacion.py"):
        assert step in script


def test_ci_runs_the_upgrade_with_the_tags() -> None:
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text()
    job = ci.split("\n  actualizacion:", 1)[1].split("\n  docker:", 1)[0]
    assert "fetch-depth: 0" in job  # sin historia no hay etiquetas
    assert "make upgrade-test" in job
