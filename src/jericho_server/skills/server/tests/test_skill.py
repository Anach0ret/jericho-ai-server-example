from pathlib import Path

from jericho.core import ConfirmationGate, CoreServices, Paths
from jericho.core.checks.base import Project
from jericho.core.checks.structure import DEFAULT_CHECKS
from jericho.core.skills.registry import InstalledSkills
from jericho.core.testing import Confirmations, execute

from jericho_server.skills.server.settings import ServerSettings
from jericho_server.skills.server.skill import ServerSkill
from jericho_server.skills.server.tests.fakes import Runner


class TestServerSkill:
    def test_skill_passes_the_structure_checks(self, tmp_path: Path) -> None:
        """То же, что `jericho check`: файлы на месте, импорты по правилам, ручки вписаны и проверены тестами."""
        skill = ServerSkill()
        core = CoreServices(Runner(), ConfirmationGate(Confirmations(), "run-1"), Paths(tmp_path / "state", tmp_path / "run"))
        skill.ready(ServerSettings(restartable=("shop_backend",), deployable=("shop",), deploy=("/usr/local/bin/deploy-site",)), core)
        project = Project(skill.directory.parents[1], InstalledSkills([skill]))

        assert [message for check in DEFAULT_CHECKS for message in check.run(project)] == []
        assert [tool.name for tool in skill.tools()] == ["server_state", "container_logs", "app_logs", "log_records", "project_file", "check_sites", "site_info", "site_protection", "server_garbage", "load_history", "access_logs", "restart_container", "deploy_site"]

    def test_without_lists_the_actions_are_there_but_switched_off(self, tmp_path: Path) -> None:
        """Пустой файл машины — свежий клон примера: `check` проходит, действия отказывают `not_configured`."""
        skill = ServerSkill()
        core = CoreServices(Runner(), ConfirmationGate(Confirmations(), "run-1"), Paths(tmp_path / "state", tmp_path / "run"))
        skill.ready(ServerSettings(), core)
        project = Project(skill.directory.parents[1], InstalledSkills([skill]))
        tools = {tool.name: tool for tool in skill.tools()}

        assert [message for check in DEFAULT_CHECKS for message in check.run(project)] == []
        assert execute(tools["restart_container"], {"container": "shop_backend"}).error == "not_configured"
        assert execute(tools["deploy_site"], {"site": "shop"}).error == "not_configured"
        assert [command.name for command in skill.commands()] == ["watch", "host-script"]
