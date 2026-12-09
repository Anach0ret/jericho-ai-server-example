"""Сводка журналов доступа сайта: строки вида `access-logs` на хосте → поля для модели.

Хост отдаёт уже посчитанное (`views.ACCESS_LOGS`): «requests N», «status 4xx N», «path N /путь», «404 N /путь»,
«agent N текст», «net N a.b.c.*», «hour дд.мм чч:00 N». Здесь строки только раскладываются по полям: так модель не
путает, где число, а где путь, и не пересчитывает сама.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from jericho_server.skills.server.application.redaction import redacted

type Top = list[tuple[int, str]]      # [(сколько, что)] — от самого частого


@dataclass(slots=True)
class Traffic:
    files: str = ""
    requests: int = 0
    monitor: int = 0                  # свой агент проверки доступности — не посетители
    bots: int = 0                     # по агенту; сканеры под браузером сюда не попадают
    not_found_total: int = 0          # ответов 404 — часть 4xx, а не все
    status: dict[str, int] = field(default_factory=dict)
    paths: Top = field(default_factory=list)
    not_found: Top = field(default_factory=list)
    agents: Top = field(default_factory=list)
    networks: Top = field(default_factory=list)
    by_hour: dict[str, int] = field(default_factory=dict)

    def add(self, line: str) -> None:
        label, _, rest = line.partition(" ")
        if label == "files":
            self.files = rest
        elif label in ("requests", "monitor", "bots") and rest.isdigit():
            setattr(self, label, int(rest))
        elif label == "missing" and rest.isdigit():
            self.not_found_total = int(rest)
        elif label == "status":
            code, _, count = rest.partition(" ")
            self.status[code] = int(count)
        elif label == "hour":
            when, _, count = rest.rpartition(" ")
            self.by_hour[when] = int(count)
        elif (top := self._top(label)) is not None:
            count, _, value = rest.partition(" ")
            if count.isdigit():
                top.append((int(count), value))

    def masked(self) -> Traffic:
        """Пути и агенты — с маской личного. Версии в агенте — до старшего номера: «Chrome/131.0.0.0» маска приняла бы
        за адрес и показала «Chrome/<ip>» (02.11.2026), а для разбора ботов хватает «Chrome/131»."""
        def clean(top: Top) -> Top:
            return [(count, redacted(value)) for count, value in top]

        agents = [(count, re.sub(r"/(\d+)(?:\.\d+)+", r"/\1", agent)) for count, agent in self.agents]
        return replace(self, paths=clean(self.paths), not_found=clean(self.not_found), agents=clean(agents))

    def _top(self, label: str) -> Top | None:
        return {"path": self.paths, "404": self.not_found, "agent": self.agents, "net": self.networks}.get(label)


def traffic(text: str) -> Traffic:
    summary = Traffic()
    for line in text.splitlines():
        summary.add(line)
    return summary
