import itertools
from typing import Any

import pytest
from django.core.management import call_command

from apps.crypto.management.commands import monali_benchmark_kdf as bench

MIB = 1024**2


def _fake_hardware(monkeypatch: pytest.MonkeyPatch, per_unit: float) -> list[tuple[int, int]]:
    """Simula una máquina: el tiempo crece con pasadas x memoria. Devuelve lo que se probó."""
    tried: list[tuple[int, int]] = []
    clock = itertools.count()
    durations: list[float] = []

    def derive(password: str, salt: bytes, ops: int, mem: int) -> bytes:
        tried.append((ops, mem))
        durations.append(per_unit * ops * mem / (64 * MIB))
        return b""

    def perf_counter() -> float:
        # Llamadas en pares (inicio, fin) alrededor de cada derivación.
        n = next(clock)
        return 0.0 if n % 2 == 0 else durations[-1]

    monkeypatch.setattr(bench, "derive_master", derive)
    monkeypatch.setattr("time.perf_counter", perf_counter)
    return tried


def test_suggests_values_near_the_target(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    tried = _fake_hardware(monkeypatch, 0.05)  # 2 pasadas x 64 MiB = 0.1 s
    call_command("monali_benchmark_kdf")
    out = capsys.readouterr().out
    assert tried[0] == (2, 64 * MIB)
    assert "MONALI_KDF_OPSLIMIT=2" in out and f"MONALI_KDF_MEMLIMIT={256 * MIB}" in out  # 0.4 s
    assert "navegador" in out


def test_raises_passes_when_memory_hits_the_cap(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    _fake_hardware(monkeypatch, 0.01)
    call_command("monali_benchmark_kdf", "--max-memoria", "128", "--objetivo", "0.1")
    out = capsys.readouterr().out
    assert f"MONALI_KDF_MEMLIMIT={128 * MIB}" in out and "MONALI_KDF_OPSLIMIT=4" in out


def test_slow_machine_keeps_the_minimum(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    _fake_hardware(monkeypatch, 1.0)  # una Raspberry Pi muy lenta: el mínimo ya pasa del objetivo
    call_command("monali_benchmark_kdf")
    out = capsys.readouterr().out
    assert "MONALI_KDF_OPSLIMIT=2" in out and f"MONALI_KDF_MEMLIMIT={64 * MIB}" in out
