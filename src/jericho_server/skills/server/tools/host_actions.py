"""Ручки действий на хосте: перезапустить контейнер и выкатить сайт. Только после «да», только названное в настройках.

Обе — EFFECT с `Approval.ASK`: «да» спрашивает каркас, и только того, кто попросил; без человека рядом (по
расписанию) каркас отказывает сам. Работа идёт на хосте в фоне — итог хост кладёт в ящик бота отдельным сообщением.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from jericho.core import Approval, Risk, Tool, ToolDescription, ToolRefusal, ToolRequest, ToolResult
from pydantic import Field, create_model

from jericho_server.skills.server.protocols import Host, HostError
from jericho_server.skills.server.views import DEPLOY_VIEW, RESTART_VIEW

STARTED = "запущено в фоне; итог придёт отдельным сообщением"


class RestartRequest(ToolRequest):
    container: str


class DeployRequest(ToolRequest):
    site: str


def _one_of(names: Sequence[str], description: str) -> Any:
    """Допустимые имена известны только из настроек — тип запроса собирается при запуске, как у load_skill.
    Список пуст — действие выключено: ручка есть (её видит `check`), но отказывает `not_configured`."""
    choice: Any = Literal[*names] if names else str  # pyright: ignore[reportInvalidTypeForm]
    return choice, Field(description=description)


def _configured(names: Sequence[str], what: str) -> None:
    if not names:
        raise ToolRefusal("not_configured", detail=f"в настройках сервера не названо ни одного {what} — это действие выключено")


def _start(host: Host, view: str, name: str) -> None:
    try:
        host.view(view, name)
    except HostError as error:
        # systemd-run не запускает вторую службу с тем же именем: чаще всего это значит «уже идёт».
        raise ToolRefusal("not_started", detail=f"хост не запустил: {error} — возможно, это уже идёт") from error


class RestartContainer(Tool[RestartRequest]):
    name = "restart_container"
    risk = Risk.EFFECT
    approval = Approval.ASK
    request_type = RestartRequest
    description = ToolDescription(
        when="просят перезапустить контейнер сайта: он завис, перезапускается по кругу, после правки настроек.",
        does=(
            "перезапускает контейнер из разрешённого списка — только после «да» пользователя: первый вызов отвечает "
            "needs_confirm, ты называешь контейнер и ждёшь «да». Работа идёт в фоне, итог придёт отдельным сообщением."
        ),
        returns='{"ok": true, "container", "detail": "запущено в фоне…"}.',
        refusals=(
            "needs_confirm — спроси «да», назвав контейнер; nobody_to_ask — по расписанию действия запрещены; "
            "invalid_parameters — такого контейнера нет в разрешённых (скажи, что перезапустить его нельзя); "
            "not_started + detail — хост не запустил, возможно, перезапуск уже идёт; not_configured — перезапуск выключен."
        ),
    )

    def __init__(self, host: Host, containers: Sequence[str]) -> None:
        self._host = host
        self._containers = tuple(containers)
        self.request_type = create_model(
            "RestartRequest", __base__=RestartRequest, container=_one_of(containers, "Контейнер из разрешённого списка.")
        )

    def consent_summary(self, arguments: Mapping[str, object]) -> str:
        return f"перезапустить контейнер {arguments.get('container')}"

    def _run(self, request: RestartRequest) -> ToolResult:
        _configured(self._containers, "контейнера")
        _start(self._host, RESTART_VIEW, request.container)
        return ToolResult.success(container=request.container, detail=STARTED)


class DeploySite(Tool[DeployRequest]):
    name = "deploy_site"
    risk = Risk.EFFECT
    approval = Approval.ASK
    request_type = DeployRequest
    description = ToolDescription(
        when="просят выкатить сайт: подтянуть свежий код и пересобрать — так же, как это делает GitHub Actions по пушу.",
        does=(
            "запускает на хосте команду выкатки этого сайта — только после «да» пользователя. Выкатка идёт минуты, в фоне; "
            "итог (готово или сбой и последние строки) придёт отдельным сообщением."
        ),
        returns='{"ok": true, "site", "detail": "запущено в фоне…"}.',
        refusals=(
            "needs_confirm — спроси «да», назвав сайт; nobody_to_ask — по расписанию действия запрещены; "
            "invalid_parameters — сайта нет в разрешённых; not_started + detail — выкатка этого сайта, возможно, уже идёт; "
            "not_configured — выкатка выключена."
        ),
    )

    def __init__(self, host: Host, sites: Sequence[str]) -> None:
        self._host = host
        self._sites = tuple(sites)
        self.request_type = create_model("DeployRequest", __base__=DeployRequest, site=_one_of(sites, "Сайт из разрешённого списка."))

    def consent_summary(self, arguments: Mapping[str, object]) -> str:
        return f"выкатить сайт {arguments.get('site')}"

    def _run(self, request: DeployRequest) -> ToolResult:
        _configured(self._sites, "сайта для выкатки")
        _start(self._host, DEPLOY_VIEW, request.site)
        return ToolResult.success(site=request.site, detail=STARTED)
