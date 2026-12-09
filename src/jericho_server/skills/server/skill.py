"""Навык server: что он отдаёт ядру и из чего собирается."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from jericho.core import Command, CoreServices, SkillConfig, Tool, output_for

from jericho_server.skills.server.adapters.host import RunnerHost
from jericho_server.skills.server.adapters.https_sites import HttpsSites
from jericho_server.skills.server.adapters.watch_file import WatchFile
from jericho_server.skills.server.application.access import SiteData
from jericho_server.skills.server.application.app_logs import LogDigest
from jericho_server.skills.server.application.garbage import GarbageTriage
from jericho_server.skills.server.application.watch import Thresholds, Watch
from jericho_server.skills.server.commands.host_script import HostScriptCommand
from jericho_server.skills.server.commands.watch import WatchCommand
from jericho_server.skills.server.settings import ServerSettings
from jericho_server.skills.server.tools.access_logs import AccessLogs
from jericho_server.skills.server.tools.app_logs import AppLogs
from jericho_server.skills.server.tools.check_sites import CheckSites
from jericho_server.skills.server.tools.container_logs import ContainerLogs
from jericho_server.skills.server.tools.host_actions import DeploySite, RestartContainer
from jericho_server.skills.server.tools.load_history import LoadHistory
from jericho_server.skills.server.tools.log_records import LogRecords
from jericho_server.skills.server.tools.project_file import ProjectFile
from jericho_server.skills.server.tools.server_garbage import ServerGarbage
from jericho_server.skills.server.tools.server_state import ServerState
from jericho_server.skills.server.tools.site_info import SiteInfo
from jericho_server.skills.server.tools.site_protection import SiteProtection
from jericho_server.skills.server.views import views


class ServerSkill(SkillConfig[ServerSettings]):
    name = "server"
    description = "состояние сервера: нагрузка, память, диск, процессы, контейнеры, службы, сайты и сертификаты."
    settings_class = ServerSettings

    WATCH_FILE = "server/watch.json"      # в папке состояния: что проверка помнит между запусками

    def ready(self, settings: ServerSettings, core: CoreServices) -> None:
        self._settings, self._core = settings, core
        self._views = views(settings.restartable, settings.deployable, settings.sites, settings.layout)
        self._host = RunnerHost(core.runner, self._views, settings.host)
        self._sites = HttpsSites(settings.site_timeout)
        self._logs = LogDigest(self._host, core.clock.now().tzinfo)
        self._access = SiteData(settings.owner, core.user)     # чьё поручение: Telegram ID из запроса бота

    def tools(self) -> Sequence[Tool[Any]]:
        settings = self._settings
        # Действия есть всегда: пустой список в файле машины — ручка отказывает `not_configured`.
        actions = (RestartContainer(self._host, settings.restartable), DeploySite(self._host, settings.deployable))
        return (
            ServerState(self._host, settings.max_chars),
            ContainerLogs(self._host, self._core.foreign, settings.max_chars),
            AppLogs(self._logs, self._core.foreign, self._core.clock.now, self._access),
            LogRecords(
                self._logs, self._core.foreign, self._core.clock.now, self._access,
                None if self._core.dry_run else output_for(settings.alerts, self.name), settings.max_chars,
            ),
            ProjectFile(self._host, self._access, settings.max_chars),
            CheckSites(self._sites, settings.sites),
            SiteInfo(self._host, settings.sites, settings.max_chars),
            SiteProtection(self._host, settings.sites, settings.max_chars),
            ServerGarbage(self._host, GarbageTriage(settings.max_chars)),
            LoadHistory(self._host, settings.max_chars),
            AccessLogs(self._host, settings.sites, self._core.foreign, self._core.clock.now),
            *actions,
        )

    def commands(self) -> Sequence[Command]:
        settings = self._settings
        thresholds = Thresholds(settings.cpu_percent, settings.disk_percent, settings.certificate_days, timedelta(minutes=settings.repeat_minutes))
        watch = Watch(self._host, self._sites, settings.sites, thresholds, self._core.clock.now, self._logs)
        memory = WatchFile(self._core.paths.state_dir / self.WATCH_FILE)
        return (WatchCommand(watch, memory, output_for(settings.alerts, self.name)), HostScriptCommand(self._views, settings.layout))
