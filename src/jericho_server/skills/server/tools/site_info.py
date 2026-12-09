"""Ручка `site_info`: карточка сайта — всё, что о нём видно на хосте."""

from __future__ import annotations

from jericho.core import Risk, Tool, ToolDescription, ToolRefusal, ToolRequest, ToolResult
from pydantic import create_model

from jericho_server.skills.server.protocols import Host
from jericho_server.skills.server.tools.sites import site_field
from jericho_server.skills.server.views import SITE_INFO_VIEW


class SiteInfoRequest(ToolRequest):
    site: str


class SiteInfo(Tool[SiteInfoRequest]):
    """Только сайты из настроек (`server.sites`): тот же список — образец аргумента в обёртке на хосте."""

    name = "site_info"
    risk = Risk.READ
    request_type = SiteInfoRequest
    description = ToolDescription(
        when=(
            "спрашивают о сайте: с каких пор он здесь, откуда отдаётся, какой контейнер и проект за ним, что выкачено "
            "последним, до какого числа сертификат, можно ли его выкатить."
        ),
        does=(
            "читает карточку сайта на хосте: nginx (имена, с каких пор включён и когда менялся, откуда статика, куда "
            "прокси), сертификат (первый выпуск, до какого числа текущий, продления, домены), контейнеры (по порту "
            "прокси), проект (папка, ветка, последний коммит, размер, есть ли выкатка). Ничего не меняет. "
            "Дата размещения — самая ранняя из следов; назови, по какому следу она видна."
        ),
        returns='{"ok": true, "site", "result": разделы «nginx:», «сертификат:», «контейнеры:», «проект:»}.',
        refusals="invalid_parameters / site_not_listed — сайта нет в списке; host_error + detail — нет связи с хостом.",
    )

    def __init__(self, host: Host, sites: tuple[str, ...], max_chars: int) -> None:
        self._host = host
        self._max_chars = max_chars
        self._sites = frozenset(sites)
        self.request_type = create_model("SiteInfoRequest", __base__=SiteInfoRequest, site=site_field(sites))

    def _run(self, request: SiteInfoRequest) -> ToolResult:
        if request.site not in self._sites:          # сайтов в настройках нет — и вида на хосте нет
            raise ToolRefusal("site_not_listed", site=request.site)
        return ToolResult.success(site=request.site, result=self._host.view(SITE_INFO_VIEW, request.site)[: self._max_chars])
