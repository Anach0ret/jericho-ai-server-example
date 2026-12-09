"""Кому видны журналы, записи и код сайтов: только владельцу.

Аудит 27.10.2026: пользователь с правом «читать» видел бы журналы всех сайтов — с данными чужих клиентов. Прав по
сайтам пока нет, поэтому эти ручки — владельцу (`server.owner`) и запускам без пользователя (наблюдатель, сводка
по расписанию, команда в терминале). Появятся другие пользователи — здесь будет «какие сайты кому».
"""

from __future__ import annotations

from jericho.core import ToolRefusal


class SiteData:
    OWNER_ONLY = "owner_only"

    def __init__(self, owner: str, user: str) -> None:
        self._owner = owner
        self._user = user          # `JERICHO_USER` запроса; пусто — запуск без пользователя

    @property
    def for_owner(self) -> bool:
        """Спрашивает владелец через бота — ему можно прислать записи напрямую."""
        return bool(self._user) and self._user == self._owner

    def check(self) -> None:
        if self._user and self._user != self._owner:
            raise ToolRefusal(self.OWNER_ONLY, detail="журналы и код сайтов показываю только владельцу — скажи об этом")
