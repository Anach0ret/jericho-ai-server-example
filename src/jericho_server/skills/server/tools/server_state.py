"""Ручка `server_state`: одно из того, что видно на хосте, — нагрузка, память, диск, процессы, контейнеры."""

from __future__ import annotations

from typing import Literal

from jericho.core import Risk, Tool, ToolDescription, ToolRequest, ToolResult
from pydantic import Field

from jericho_server.skills.server.application.hardening import access_risk
from jericho_server.skills.server.application.redaction import redacted
from jericho_server.skills.server.application.stats import by_memory
from jericho_server.skills.server.protocols import Host

What = Literal[
    "uptime", "load", "memory", "disk", "processes", "containers", "container-stats", "failed-services", "updates",
    "nginx-errors", "fail2ban", "docker-disk", "certbot-timer", "listening-ports", "container-health", "oom",
    "service-errors", "timers", "nginx-test", "traffic-volume", "security-audit",
]


class ServerStateRequest(ToolRequest):
    what: What = Field(
        description=(
            "Что посмотреть: uptime — сколько работает; load — средняя нагрузка и число ядер; memory — память; "
            "disk — место на дисках; processes — самые нагруженные процессы; containers — контейнеры и их "
            "состояние; container-stats — нагрузка контейнеров, от самого большого потребления памяти; failed-services — упавшие службы; updates — "
            "сколько обновлений ждёт (security — из них по безопасности), нужна ли перезагрузка, каким службам нужен "
            "перезапуск (needrestart: SVC — служба, KSTA 1 — ядро актуально, 2–3 — новое ядро ждёт перезагрузки), что "
            "ставил unattended-upgrades; nginx-errors — сколько строк в журналах ОШИБОК nginx за сегодня по "
            "файлам (это не число запросов и не число ботов — их считает access_logs); fail2ban — все клетки: что "
            "защищено, сколько отбито и забанено; docker-disk — место под образы, контейнеры, тома и кеш сборки; "
            "certbot-timer — когда certbot продлит сертификаты; listening-ports — какие порты открыты и каким процессом "
            "(0.0.0.0 и [::] — снаружи, 127.0.0.1 — только изнутри); container-health — перезапуски, убит ли нехваткой "
            "памяти, healthcheck; oom — убийства процессов из-за памяти за 7 дней; service-errors — ошибки служб за "
            "сутки; timers — все таймеры systemd; nginx-test — проверка конфигурации nginx; traffic-volume — трафик сервера по дням и месяцам "
            "(vnstat); security-audit — ночной аудит безопасности lynis: hardening_index (0–100), warnings, suggestions "
            "в виде «ТЕСТ|что|подробности|как исправить|», и с каких пор работает служба SSH (это не время работы сервера)."
        )
    )


class ServerState(Tool[ServerStateRequest]):
    name = "server_state"
    risk = Risk.READ
    request_type = ServerStateRequest
    description = ToolDescription(
        when=(
            "спрашивают, что с сервером: нагрузка, память, диск, процессы и контейнеры, что упало или перезапускалось, "
            "открытые порты, fail2ban, ошибки служб, таймеры, конфиг nginx, обновления и перезапуски, трафик, аудит "
            "безопасности."
        ),
        does="читает одно из состояний хоста. Ничего не меняет. Для полной картины вызывай несколько раз — по одному на то, что нужно.",
        returns=(
            '{"ok": true, "what", "result": вывод как есть — строки таблицы; длинный обрезан; у security-audit ещё '
            '"access_risk"?: {"tests": тесты lynis про SSH, файрвол и вход, "why": чем рискует изменение и что проверить}}.'
        ),
        refusals="host_error + detail — нет связи с хостом или он отказал: скажи об этом, не придумывай цифры.",
    )

    # Порты (127.0.0.1, 0.0.0.0) маскировать нельзя: в адресе весь смысл — открыт ли порт наружу.
    REDACTED = frozenset({"fail2ban", "oom", "service-errors"})

    def __init__(self, host: Host, max_chars: int) -> None:
        self._host = host
        self._max_chars = max_chars

    def _run(self, request: ServerStateRequest) -> ToolResult:
        result = self._host.view(request.what)
        if request.what == "container-stats":
            result = by_memory(result)          # «кто ест больше всего» — порядок от кода, модель его путала
        if request.what in self.REDACTED:
            result = redacted(result)           # числа нужны, адреса и личное — нет
        notes = access_risk(result) if request.what == "security-audit" else {}     # советы, способные закрыть вход
        return ToolResult.success(what=request.what, result=result[: self._max_chars], **notes)
