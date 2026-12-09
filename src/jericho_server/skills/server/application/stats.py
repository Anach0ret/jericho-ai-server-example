"""Нагрузка контейнеров по убыванию памяти: порядок даёт код, а не модель (она его путала)."""

from __future__ import annotations

import re

_UNITS = {"b": 1, "kb": 1e3, "kib": 1024, "mb": 1e6, "mib": 1024**2, "gb": 1e9, "gib": 1024**3}
_AMOUNT = re.compile(r"^\s*([\d.]+)\s*([A-Za-z]+)")


def by_memory(stats: str) -> str:
    """Строки `имя | % CPU | память` — от самого большого потребления памяти. Неразборчивые — в конце, как были."""
    return "\n".join(sorted(stats.splitlines(), key=lambda line: -_bytes(line.split("|")[2] if line.count("|") >= 2 else "")))


def _bytes(usage: str) -> float:
    """«129.2MiB / 256MiB» → байты занятого; не разобралось — 0."""
    match = _AMOUNT.match(usage)
    if match is None:
        return 0.0
    return float(match.group(1)) * _UNITS.get(match.group(2).casefold(), 0)
