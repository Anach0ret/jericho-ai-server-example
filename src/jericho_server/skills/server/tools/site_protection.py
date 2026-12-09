"""Ручка `site_protection`: что из защиты сайта настроено на самом деле."""

from __future__ import annotations

from jericho.core import Risk, Tool, ToolDescription, ToolRefusal, ToolRequest, ToolResult
from pydantic import create_model

from jericho_server.skills.server.application.redaction import redacted
from jericho_server.skills.server.protocols import Host
from jericho_server.skills.server.tools.sites import site_field
from jericho_server.skills.server.views import SITE_PROTECTION_VIEW


class SiteProtectionRequest(ToolRequest):
    site: str


class SiteProtection(Tool[SiteProtectionRequest]):
    """Журнал 02.11.2026: на «что из защиты уже есть» модель ответила «ограничения в nginx не настроены» — при
    `limit_req` на двух сайтах: проверить было нечем. Теперь — строки самого конфига и настоящий ответ сайта."""

    name = "site_protection"
    risk = Risk.READ
    request_type = SiteProtectionRequest
    description = ToolDescription(
        when="спрашивают, как защищён сайт: лимиты запросов, блокировки ботов и агентов, заголовки безопасности, robots.txt, что из мер уже есть.",
        does=(
            "читает на хосте строки конфига nginx сайта про защиту (limit_req, limit_conn, User-Agent, return 444, "
            "deny/allow, add_header, include с их содержимым), общие зоны из nginx.conf, заголовки настоящего ответа "
            "сайта и его robots.txt. Ничего не меняет. Чего в выводе нет — того в конфиге нет; fail2ban — server_state(fail2ban)."
        ),
        returns='{"ok": true, "site", "result": разделы «nginx.conf и conf.d», «<конфиг> — строки про защиту», «заголовки ответа», «robots.txt»}.',
        refusals="site_not_listed — сайта нет в списке; host_error + detail — нет связи с хостом.",
    )

    def __init__(self, host: Host, sites: tuple[str, ...], max_chars: int) -> None:
        self._host = host
        self._sites = frozenset(sites)
        self._max_chars = max_chars
        self.request_type = create_model("SiteProtectionRequest", __base__=SiteProtectionRequest, site=site_field(sites))

    def _run(self, request: SiteProtectionRequest) -> ToolResult:
        if request.site not in self._sites:
            raise ToolRefusal("site_not_listed", site=request.site)
        return ToolResult.success(site=request.site, result=redacted(self._host.view(SITE_PROTECTION_VIEW, request.site))[: self._max_chars])
