"""Журналы приложений Django — сводкой: одинаковые записи в одну группу, шум ботов — одной строкой.

Модели — группы с числом, первым и последним разом и одним примером, а не мегабайты журнала: так дешевле, бесплатные
лимиты Gemini целы, и пересказывать ей нечего лишнего. Порядок и счёт делает код: модель их путала бы (как `stats.py`).
Текст проходит ту же маскировку, что журнал контейнера: в журналах приложений — почта и имена клиентов, адреса.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from jericho_server.skills.server.application.redaction import redacted
from jericho_server.skills.server.protocols import Host
from jericho_server.skills.server.views import APP_LOGS_VIEW

LEVELS = ("CRITICAL", "ERROR", "WARNING")      # от важного; INFO и DEBUG хост не отдаёт — только их число
SERIOUS = frozenset(LEVELS[:2])                 # о них — тревога наблюдателя

# Шум: это пишут боты, а не поломки. Считается одной строкой, в группы не идёт и тревог не поднимает.
NOISE = (
    ("django.request", "Not Found:", "404 — несуществующие адреса (боты)"),
    ("django.security.DisallowedHost", "", "запросы на чужое имя сайта (боты)"),
)

_PROJECT = re.compile(r"^== (\S+) (\S+)$")
_RECORD = re.compile(r"^> (\S+) (\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+\] ([A-Z]+) (\S+?): ?(.*))$")
_COUNT = re.compile(r"^# (\S+) ([A-Z]+) (\d+)$")
_LATEST = re.compile(r"^@ (\S+) ([A-Z]+) (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)$")
_ROTATED = re.compile(r"(\.log)\.\d+$")
_SHAPE = (
    (re.compile(r"'[^']*'|\"[^\"]*\""), "'…'"),          # строки в кавычках: имена, адреса, значения
    (re.compile(r"/\S*"), "/…"),                          # пути и адреса запросов
    (re.compile(r"\d+"), "N"),                            # номера, коды, время
)


@dataclass(frozen=True, slots=True)
class LogRecord:
    file: str
    time: datetime
    level: str
    logger: str
    message: str
    line: str = ""                       # первая строка записи — как она в журнале
    trace: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        """Запись как она в журнале: первая строка и трассировка (хост сокращает её до 8 строк и последней)."""
        return "\n".join((self.line, *self.trace))

    @property
    def cause(self) -> str:
        """Последняя строка трассировки — «Исключение: текст»: по ней видно, что сломалось, а не где."""
        return self.trace[-1].strip() if self.trace else ""


@dataclass(slots=True)
class LogGroup:
    """Одинаковые записи: тот же логгер, уровень и сообщение с точностью до чисел, путей и строк в кавычках."""

    key: str
    level: str
    logger: str
    files: set[str]
    first: datetime
    last: datetime
    sample: str
    count: int = 1

    @property
    def serious(self) -> bool:
        return self.level in SERIOUS

    def add(self, record: LogRecord, files: Iterable[str]) -> None:
        self.count += 1
        self.files.update(files)
        self.first, self.last = min(self.first, record.time), max(self.last, record.time)

    def to_dict(self) -> dict[str, object]:
        return {
            "level": self.level, "logger": self.logger, "files": sorted(self.files), "count": self.count,
            "first": f"{self.first:%d.%m %H:%M}", "last": f"{self.last:%d.%m %H:%M}", "sample": self.sample,
        }


@dataclass(slots=True)
class ProjectLogs:
    """Что хост отдал об одном проекте: записи WARNING и выше и сколько записей каждого уровня в каждом файле."""

    project: str
    zone: str
    counts: dict[str, dict[str, int]] = field(default_factory=dict[str, dict[str, int]])
    latest: dict[str, dict[str, datetime]] = field(default_factory=dict[str, dict[str, datetime]])   # последняя запись уровня за всю историю файла
    records: list[LogRecord] = field(default_factory=list[LogRecord])

    @property
    def truncated(self) -> bool:
        """Хост отдаёт до 3000 записей на файл: записей в счёте больше, чем пришло, — сводка неполная."""
        counted = sum(n for levels in self.counts.values() for level, n in levels.items() if level in LEVELS)
        return counted > len(self.records)


@dataclass(frozen=True, slots=True)
class LogSummary:
    """Сводка проекта: группы от серьёзного к частому, шум ботов числом, счётчики по файлам."""

    project: str
    counts: Mapping[str, Mapping[str, int]]
    latest: Mapping[str, Mapping[str, datetime]]
    groups: tuple[LogGroup, ...]
    noise: Mapping[str, int]
    truncated: bool = False

    @property
    def errors(self) -> tuple[LogGroup, ...]:
        """ERROR и выше — о них тревога наблюдателя."""
        return tuple(group for group in self.groups if group.serious)

    def to_dict(self, limit: int) -> dict[str, object]:
        data: dict[str, object] = {
            "project": self.project, "files": self.counts,
            "last_seen": {file: {level: f"{time:%d.%m.%Y %H:%M}" for level, time in levels.items()} for file, levels in self.latest.items()},
            "problems": [group.to_dict() for group in self.groups[:limit]],
        }
        if len(self.groups) > limit:
            data["more_problems"] = len(self.groups) - limit
        if self.noise:
            data["noise"] = self.noise
        if self.truncated:
            data["truncated"] = True
        return data


class LogDigest:
    """Читает журналы приложений на хосте и сводит их. Время записей — в поясе ассистента `zone`."""

    def __init__(self, host: Host, zone: tzinfo | None = None) -> None:
        self._host = host
        self._zone = zone

    def since(self, moment: datetime, project: str = "") -> list[LogSummary]:
        """Сводка: `project` пусто — все проекты с журналами. Нет связи с хостом — `HostError`."""
        return [summarize(logs) for logs in self.read(moment, project)]

    def read(self, moment: datetime, project: str = "", file: str = "", level: str = "WARNING") -> list[ProjectLogs]:
        """Записи уровня `level` и выше с момента `moment`: `file` пусто — все журналы проекта."""
        output = self._host.view(APP_LOGS_VIEW, project or "all", str(int(moment.timestamp())), file or "all", level)
        return parse(output, self._zone)


def parse(output: str, zone: tzinfo | None = None) -> list[ProjectLogs]:
    """Вывод вида `app-logs` → проекты с записями и счётчиками. Время переводится из пояса проекта в `zone`.

    Строки вывода: «== проект пояс», «> файл [время] УРОВЕНЬ логгер: сообщение», «| строка трассировки»,
    «# файл УРОВЕНЬ число», «@ файл УРОВЕНЬ время последней записи». Строка не по образцу или до первого проекта
    пропускается.
    """
    projects: list[ProjectLogs] = []
    head: LogRecord | None = None
    trace: list[str] = []
    for line in [*output.splitlines(), ""]:
        if line.startswith("| ") and head is not None:
            trace.append(line[2:])
            continue
        if head is not None:
            projects[-1].records.append(replace(head, trace=tuple(trace)))
            head, trace = None, []
        if match := _PROJECT.match(line):
            projects.append(ProjectLogs(match[1], match[2]))
        elif projects and (match := _RECORD.match(line)):
            head = LogRecord(_file(match[1]), _moved(match[3], projects[-1].zone, zone), match[4], match[5], match[6], match[2])
        elif projects and (match := _COUNT.match(line)):
            levels = projects[-1].counts.setdefault(_file(match[1]), {})
            levels[match[2]] = levels.get(match[2], 0) + int(match[3])
        elif projects and (match := _LATEST.match(line)):
            time = _moved(match[3], projects[-1].zone, zone)
            latest = projects[-1].latest.setdefault(_file(match[1]), {})
            latest[match[2]] = max(latest.get(match[2], time), time)
    return projects


def distinct(records: Iterable[LogRecord]) -> list[tuple[LogRecord, tuple[str, ...]]]:
    """Записи без повторов между файлами — с файлами, где каждая есть.

    Ошибка пишется и в django.log, и в errors.log — это одна запись в двух файлах. Две одинаковые записи в одном
    файле — две: в этом файле таких больше, чем в любом другом, — значит, событие повторилось.
    """
    found: list[tuple[LogRecord, list[str]]] = []
    seen: dict[tuple[object, ...], list[int]] = {}
    for record in records:
        same = seen.setdefault((record.time, record.level, record.logger, record.message), [])
        place = next((index for index in same if record.file not in found[index][1]), None)
        if place is None:
            same.append(len(found))
            found.append((record, [record.file]))
        else:
            found[place][1].append(record.file)
    return [(record, tuple(files)) for record, files in found]


def bot_noise(record: LogRecord) -> str | None:
    """Чем запись шумит, если это боты (404, чужое имя сайта); не шум — None."""
    for logger, start, label in NOISE:
        if record.logger == logger and record.message.startswith(start):
            return label
    return None


def summarize(logs: ProjectLogs) -> LogSummary:
    """Записи → группы и шум; запись в двух файлах считается один раз (`distinct`)."""
    groups: dict[str, LogGroup] = {}
    noise: dict[str, int] = {}
    for record, files in distinct(logs.records):
        if (label := bot_noise(record)) is not None:
            noise[label] = noise.get(label, 0) + 1
            continue
        key = signature(record)
        if (group := groups.get(key)) is None:
            groups[key] = LogGroup(key, record.level, record.logger, set(files), record.time, record.time, _sample(record))
        else:
            group.add(record, files)
    ordered = sorted(groups.values(), key=lambda group: (LEVELS.index(group.level) if group.level in LEVELS else 0, -group.count))
    return LogSummary(logs.project, logs.counts, logs.latest, tuple(ordered), noise, logs.truncated)


def signature(record: LogRecord) -> str:
    return "|".join((record.logger, record.level, _shape(record.message), _shape(record.cause)))


def _shape(text: str) -> str:
    text = redacted(text)
    for pattern, replacement in _SHAPE:
        text = pattern.sub(replacement, text)
    return text[:200]


def _sample(record: LogRecord) -> str:
    sample = redacted(record.message)[:200]
    cause = redacted(record.cause)[:200]
    return f"{sample} → {cause}" if cause and cause not in sample else sample


def _file(name: str) -> str:
    """`django.log.3` — тот же журнал, что `django.log`."""
    return _ROTATED.sub(r"\1", name)


def _moved(stamp: str, project_zone: str, zone: tzinfo | None) -> datetime:
    """Время записи в поясе проекта → в пояс ассистента."""
    time = datetime.fromisoformat(stamp).replace(tzinfo=_zone(project_zone))
    return time.astimezone(zone) if zone else time


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")
