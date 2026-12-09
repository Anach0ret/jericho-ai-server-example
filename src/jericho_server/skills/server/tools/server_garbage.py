"""Ручка `server_garbage`: что на сервере можно убрать — найти и объяснить, а удаляет владелец."""

from __future__ import annotations

from jericho.core import Risk, Tool, ToolDescription, ToolRequest, ToolResult

from jericho_server.skills.server.application.garbage import GarbageTriage
from jericho_server.skills.server.protocols import Host
from jericho_server.skills.server.views import GARBAGE_VIEW


class ServerGarbageRequest(ToolRequest):
    pass


class ServerGarbage(Tool[ServerGarbageRequest]):
    """Журнал 02.11.2026: 22 старых образа, тома и образы остановленного Plausible, конфиг nginx на мёртвый порт —
    всё нашлось руками. Теперь — одной ручкой; удалять ей нечем: решение и команда — за владельцем.
    Задача 102 (11.11.2026): что из найденного доказанно лишнее, решает код (`GarbageTriage`), а не модель по имени файла."""

    name = "server_garbage"
    risk = Risk.READ
    request_type = ServerGarbageRequest
    description = ToolDescription(
        when="спрашивают, что на сервере лишнее, что можно убрать или почистить, куда ушло место; еженедельная проверка мусора.",
        does=(
            "читает на хосте кандидатов в мусор: образы без тега и без контейнеров, тома без контейнеров (с проектом "
            "compose, датой, размером), остановленные контейнеры, сколько Docker может освободить, включённые сайты "
            "nginx на порт, который никто не слушает, выключенные конфиги, сертификаты без сайта, журналы, пакеты "
            "(autoremove, кеш apt, ядра), проекты без сайта и контейнера — и ставит каждой находке вердикт. Ничего не удаляет."
        ),
        returns=(
            '{"ok": true, "findings": [{"section", "verdict", "why", "items": строки «что | размер | дата», "omitted"?: '
            'сколько строк не поместилось}]}. verdict: removable — основание есть, можно дать команду поимённо; '
            "check_purpose — назначение не доказано: спроси владельца, команды удаления не давай; kept — оставлено "
            "нарочно, в команды не включать; info — размеры и счётчики. Пустые items — там чисто."
        ),
        refusals="host_error + detail — нет связи с хостом.",
    )

    def __init__(self, host: Host, triage: GarbageTriage) -> None:
        self._host = host
        self._triage = triage

    def _run(self, request: ServerGarbageRequest) -> ToolResult:
        return ToolResult.success(findings=self._triage.findings(self._host.view(GARBAGE_VIEW)))
