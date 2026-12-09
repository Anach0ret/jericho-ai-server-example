"""Протоколы навыка: хост и сайты."""

from __future__ import annotations

from typing import Protocol

from jericho.core import PortError

from jericho_server.skills.server.entities import SiteState


class HostError(PortError):
    """Хост не ответил: нет связи по SSH, обёртка отказала или команда завершилась ошибкой."""

    code = "host_error"


class Host(Protocol):
    """Хост, на котором работает ассистент. Видно только то, что есть в таблице видов (`views.py`)."""

    def view(self, name: str, *arguments: str) -> str:
        """Вывод вида как текст. Неудача — `HostError`."""
        ...


class Sites(Protocol):
    def check(self, site: str) -> SiteState:
        """Ошибок не бросает: сайт, который не ответил, — это `SiteState` с `error`."""
        ...
