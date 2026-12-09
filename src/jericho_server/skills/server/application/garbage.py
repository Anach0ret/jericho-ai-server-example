"""Находки уборки — что доказанно лишнее, а у чего сначала выяснить назначение.

Переписка 04–09.11.2026 (задача 102): ассистент советовал `sudo rm` выключенного конфига nginx, в котором хранился
конфиг другого сайта со времени передачи стенда. Бэкап, выключенный конфиг, том без контейнера, сайт на неслушающий порт,
остановленный контейнер, проект без сайта — всё это не доказывает, что объект не нужен. Поэтому вердикт и его
причину ставит код по разделу (а для образов — по имени), а не модель по имени и дате файла. Раздел, которого нет в
таблице, получает самый осторожный вердикт: новая проверка в виде не становится мусором сама.

Код отвечает за вердикт в результате ручки; что модель напишет свободным текстом, он не гарантирует — это проверяют
фразы `evals.md`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Verdict(StrEnum):
    REMOVABLE = "removable"            # основание есть, вернуть можно: допустима поимённая команда
    CHECK_PURPOSE = "check_purpose"    # назначение не доказано: спросить владельца, команды удаления не давать
    KEPT = "kept"                      # оставлено нарочно: в команды не включать
    INFO = "info"                      # размер или счётчик, а не находка


@dataclass(frozen=True)
class Rule:
    verdict: Verdict
    why: str


@dataclass(frozen=True)
class ItemRule:
    """Правило для строки раздела: подходит ли строка — по началу `ref | …` (имя образа)."""

    matches: Callable[[str], bool]
    rule: Rule


@dataclass
class Finding:
    section: str
    rule: Rule
    items: list[str]
    omitted: int = 0

    def as_dict(self) -> dict[str, Any]:
        found: dict[str, Any] = {"section": self.section, "verdict": str(self.rule.verdict), "why": self.rule.why, "items": self.items}
        if self.omitted:
            found["omitted"] = self.omitted
        return found


UNKNOWN = Rule(Verdict.CHECK_PURPOSE, "раздел не размечен кодом: назначение не проверено")

# Что делать с вердиктом (спросить владельца, команду не давать) — в описании ручки и SKILL.md; здесь — причина.
SECTIONS: dict[str, Rule] = {
    "docker: образы без тега": Rule(Verdict.REMOVABLE, "без тега и без контейнера: не запустить по имени, не откатиться"),
    "docker: образы без контейнеров": Rule(Verdict.REMOVABLE, "без контейнера: вернуть — пересборкой или из реестра"),
    "docker: тома без контейнеров": Rule(Verdict.CHECK_PURPOSE, "в томе данные проекта: без бэкапа не вернуть"),
    "docker: остановленные контейнеры": Rule(Verdict.CHECK_PURPOSE, "остановлен — не значит не нужен: бывает выключен на время"),
    "docker: занято и можно освободить": Rule(Verdict.INFO, "«можно освободить» включает оставленное нарочно: общий prune не советуй"),
    "nginx: включённые сайты, за которыми никто не слушает": Rule(
        Verdict.CHECK_PURPOSE, "сайт мог упасть или быть остановлен на время; посетители сейчас получают 502"),
    "nginx: конфиги в sites-available, которые не включены": Rule(
        Verdict.CHECK_PURPOSE, "выключенный конфиг или копия может быть единственной записью настроек сайта; имя и дата — не довод"),
    "сертификаты, для которых нет сайта": Rule(Verdict.CHECK_PURPOSE, "сайт может быть выключен на время или под другим именем"),
    "журналы": Rule(Verdict.INFO, "чистить ротацией (journalctl --vacuum-size, logrotate), активный журнал не удалять"),
    "пакеты": Rule(Verdict.INFO, "apt-get clean и apt autoremove — штатная уборка"),
    "проекты, к которым не ведёт ни сайт, ни контейнер": Rule(Verdict.CHECK_PURPOSE, "код, настройки и данные: вернуть — из git и бэкапа"),
}


def _image(prefixes: Sequence[str] = (), parts: Sequence[str] = ()) -> Callable[[str], bool]:
    def matches(line: str) -> bool:
        ref = line.split("|", 1)[0].strip()
        return ref.startswith(tuple(prefixes)) or any(part in ref for part in parts)
    return matches


# Внутри раздела «образы без контейнеров»: первое подошедшее правило побеждает, иначе — правило раздела.
ITEMS: dict[str, tuple[ItemRule, ...]] = {
    "docker: образы без контейнеров": (
        ItemRule(_image(prefixes=("jericho-server:", "jericho-bot:")), Rule(
            Verdict.KEPT, "образ ассистента: выкатка (`push.sh`) хранит два последних — предыдущий для отката")),
        ItemRule(_image(prefixes=("ghcr.io/astral-sh/uv",), parts=("_frontend:", "-frontend:")), Rule(
            Verdict.REMOVABLE, "образ сборки: при следующей выкатке соберётся или скачается заново")),
    ),
}


class GarbageTriage:
    """Вывод вида `garbage` («== раздел» и строки) → находки с вердиктом и причиной.

    Разделы и причины отдаются всегда — без них строка находки теряет вердикт; их размер задан таблицей (~1,3 тыс.
    знаков). `max_chars` ограничивает весь текст, пока он больше этой части; меньше — строк не будет, но их число
    видно в `omitted` (повтор 11.11.2026)."""

    def __init__(self, max_chars: int) -> None:
        self._max_chars = max_chars

    def findings(self, text: str) -> list[dict[str, Any]]:
        findings: list[Finding] = []
        for section, lines in self._sections(text):
            findings.extend(self._sorted(section, lines))
        self._fit(findings)
        return [finding.as_dict() for finding in findings]

    @staticmethod
    def _sections(text: str) -> Iterator[tuple[str, list[str]]]:
        section, lines = "", list[str]()
        for line in text.splitlines():
            if line.startswith("== "):
                if section or lines:
                    yield section, lines
                section, lines = line[3:].strip(), []
            elif line.strip():
                lines.append(line.strip())
        if section or lines:
            yield section, lines

    @staticmethod
    def _sorted(section: str, lines: list[str]) -> list[Finding]:
        """Одна находка на раздел; строки с особым правилом — своими находками того же раздела."""
        default = SECTIONS.get(section, UNKNOWN)
        groups: dict[Rule, Finding] = {default: Finding(section, default, [])}
        for line in lines:
            rule = next((item.rule for item in ITEMS.get(section, ()) if item.matches(line)), default)
            groups.setdefault(rule, Finding(section, rule, [])).items.append(line)
        return [finding for rule, finding in groups.items() if finding.items or rule is default]

    def _fit(self, findings: list[Finding]) -> None:
        """Строки сверх бюджета не отдаются, но их число видно (`omitted`): «ещё N» вместо молчаливого обреза.
        В бюджет идут и раздел с причиной: они нужны всегда, поэтому строки — из того, что осталось после них."""
        budget = self._max_chars - sum(len(finding.section) + len(finding.rule.why) for finding in findings)
        for finding in findings:
            kept = 0
            for line in finding.items:
                if budget < len(line):
                    break
                budget -= len(line)
                kept += 1
            finding.omitted, finding.items = len(finding.items) - kept, finding.items[:kept]
