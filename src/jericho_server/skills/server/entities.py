"""Понятия навыка: вид состояния хоста, проверка сайта, тревога."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Argument:
    """Аргумент вида: имя переменной в команде и образец, которому значение обязано соответствовать целиком."""

    name: str        # CONTAINER — в команде это "$CONTAINER"
    pattern: str     # только безопасные знаки: значение подставляется в команду на хосте

    def accepts(self, value: str) -> bool:
        return re.fullmatch(self.pattern, value) is not None


@dataclass(frozen=True, slots=True)
class View:
    """Что можно узнать о хосте одним именем: команда на хосте и то, что модель о ней читает."""

    name: str
    command: str                            # команда оболочки на хосте; аргументы — переменными "$ИМЯ"
    description: str
    arguments: tuple[Argument, ...] = ()
    privileged: bool = False                # нужен root: на хосте команда — в своём помощнике, его зовёт `sudo -n`
    changes: bool = False                   # что-то меняет на хосте: «вхолостую» не выполняется, нужна ручка EFFECT

    def check(self, values: Sequence[str]) -> None:
        """Значения аргументов годятся — или `ValueError`: до хоста такой вызов не дойдёт."""
        if len(values) != len(self.arguments):
            raise ValueError(f"{self.name}: expected {len(self.arguments)} arguments, got {len(values)}")
        wrong = [argument.name for argument, value in zip(self.arguments, values, strict=True) if not argument.accepts(value)]
        if wrong:
            raise ValueError(f"{self.name}: wrong {', '.join(wrong)}")

    def script(self) -> str:
        """Команда с аргументами из позиционных параметров: `CONTAINER="$1"; LINES="$2"; …`."""
        assignments = "".join(f'{argument.name}="${index}"; ' for index, argument in enumerate(self.arguments, start=1))
        return assignments + self.command


@dataclass(frozen=True, slots=True)
class HostLayout:
    """Как устроен хост, на котором живут сайты: это знает файл машины, а не код (`server.projects` и т. д.).

    Умолчания — по стандарту проектов Django + Vue: проект — папка в `projects`, журналы — `backend/data/logs`,
    настройки — `backend/config`; бот и ассистент в контейнерах — uid 1000, папка обмена — `/srv/jericho/exchange`.
    """

    projects: str = "/srv/projects"         # корень проектов на хосте
    deploy: tuple[str, ...] = ()            # команда выкатки сайта; имя сайта — последним аргументом
    exchange: str = "/srv/jericho/exchange"    # папка обмена с ботом на хосте: туда хост кладёт итог фоновой работы
    uid: int = 1000                         # чей файл ответа: бот и ассистент в контейнерах


@dataclass(frozen=True, slots=True)
class SiteState:
    """Как отвечает сайт: код HTTPS, время ответа, сколько дней до конца сертификата. `error` — не ответил."""

    site: str
    status: int | None = None
    ms: int | None = None
    days_left: int | None = None
    error: str = ""

    @property
    def answers(self) -> bool:
        return self.status is not None and self.status < 400

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {"site": self.site}
        if self.error:
            return {**data, "error": self.error}
        return {**data, "status": self.status, "ms": self.ms, "certificate_days": self.days_left}


@dataclass(frozen=True, slots=True)
class Alert:
    """Отклонение, о котором надо сказать владельцу. `key` — одно и то же отклонение между проверками."""

    key: str          # «disk:/», «process:1234:linuxsys», «site:example.com»
    text: str


STANDARD_LAYOUT = HostLayout()      # хост по стандарту — для проб и тестов без файла машины
