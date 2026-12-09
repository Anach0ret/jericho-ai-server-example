"""Ручка `check_sites`: отвечают ли сайты по HTTPS и сколько дней до конца сертификатов."""

from __future__ import annotations

from collections.abc import Sequence

from jericho.core import Risk, Tool, ToolDescription, ToolRefusal, ToolRequest, ToolResult

from jericho_server.skills.server.protocols import Sites


class CheckSitesRequest(ToolRequest):
    """Параметров нет: проверяются сайты из настроек навыка."""


class CheckSites(Tool[CheckSitesRequest]):
    name = "check_sites"
    risk = Risk.READ
    request_type = CheckSitesRequest
    description = ToolDescription(
        when="спрашивают, работают ли сайты, всё ли с ними в порядке, когда кончаются сертификаты.",
        does="запрашивает главную страницу каждого сайта из настроек по HTTPS: код ответа, время, срок сертификата. Ничего не меняет.",
        returns='{"ok": true, "sites": [{"site", "status", "ms", "certificate_days"} или {"site", "error"}]}.',
        refusals="no_sites — список сайтов в настройках пуст.",
    )

    def __init__(self, sites: Sites, names: Sequence[str]) -> None:
        self._sites = sites
        self._names = tuple(names)

    def _run(self, request: CheckSitesRequest) -> ToolResult:
        if not self._names:
            raise ToolRefusal("no_sites", detail="в настройках навыка server нет сайтов")
        return ToolResult.success(sites=[self._sites.check(name).to_dict() for name in self._names])
