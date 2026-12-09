"""Ручка `load_history`: что было с нагрузкой по часам за прошедший день — по истории sysstat."""

from __future__ import annotations

from jericho.core import Risk, Tool, ToolDescription, ToolRequest, ToolResult
from pydantic import Field

from jericho_server.skills.server.protocols import Host
from jericho_server.skills.server.views import LOAD_HISTORY_VIEW


class LoadHistoryRequest(ToolRequest):
    days_ago: int = Field(default=0, ge=0, le=27, description="0 — сегодня, 1 — вчера и т. д.")


class LoadHistory(Tool[LoadHistoryRequest]):
    """`server_state` видит только «сейчас»; «что было вчера в 15:00, когда шли сканеры» — отсюда."""

    name = "load_history"
    risk = Risk.READ
    request_type = LoadHistoryRequest
    description = ToolDescription(
        when="спрашивают, что было с нагрузкой раньше: вчера, ночью, в час пика, во время сканирования; когда сервер был занят больше всего.",
        does="читает историю sysstat за один день, свёрнутую по часам кодом. Ничего не меняет.",
        returns=(
            '{"ok": true, "days_ago", "result": «day дд.мм.гггг, cores N» и строки «hour ЧЧ:00 load средняя peak пик cpu % '
            'iowait % steal % mem %»}. Нагрузка сравнивается с числом ядер; steal — время, отнятое соседями по VPS.'
        ),
        refusals="host_error + detail — нет связи с хостом или истории за этот день (sysstat хранит около месяца).",
    )

    def __init__(self, host: Host, max_chars: int) -> None:
        self._host = host
        self._max_chars = max_chars

    def _run(self, request: LoadHistoryRequest) -> ToolResult:
        result = self._host.view(LOAD_HISTORY_VIEW, str(request.days_ago))
        return ToolResult.success(days_ago=request.days_ago, result=result[: self._max_chars])
