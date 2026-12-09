import json
import os
import subprocess
from pathlib import Path

import pytest

from jericho_server.skills.server.adapters.host import RunnerHost
from jericho_server.skills.server.application.host_script import HELPERS, helpers, sudoers, wrapper
from jericho_server.skills.server.entities import HostLayout
from jericho_server.skills.server.protocols import HostError
from jericho_server.skills.server.tests.fakes import Runner
from jericho_server.skills.server.views import VIEWS, views

SSH = ("ssh", "-i", "/config/host_key", "jericho@host.docker.internal")


class TestRunnerHost:
    def test_over_ssh_goes_the_view_name_not_a_command(self) -> None:
        runner = Runner()

        RunnerHost(runner, VIEWS, SSH).view("container-logs", "blog", "20")

        assert runner.commands == [[*SSH, "container-logs blog 20"]]

    def test_without_ssh_the_same_command_runs_here(self) -> None:
        runner = Runner()

        RunnerHost(runner, VIEWS).view("memory")

        assert runner.commands == [["sh", "-c", "free -m", "memory"]]

    @pytest.mark.parametrize(("name", "arguments"), [("reboot", ()), ("container-logs", ("x;id", "5")), ("container-logs", ("x",))])
    def test_unknown_view_or_bad_arguments_never_leave_the_container(self, name: str, arguments: tuple[str, ...]) -> None:
        runner = Runner()

        with pytest.raises(HostError):
            RunnerHost(runner, VIEWS, SSH).view(name, *arguments)
        assert runner.commands == []


class TestHostScript:
    """Обёртка на хосте — вторая линия: пропускает только виды из той же таблицы и с теми же образцами."""

    @pytest.fixture
    def script(self, tmp_path: Path) -> Path:
        file = tmp_path / "jericho-host"
        file.write_text(wrapper(VIEWS), encoding="utf-8")
        logger = tmp_path / "bin" / "logger"           # отказ пишется в системный журнал — в тесте подменён
        logger.parent.mkdir()
        logger.write_text("#!/bin/sh\necho \"$@\" >> \"$(dirname \"$0\")/log\"\n", encoding="utf-8")
        logger.chmod(0o755)
        return file

    def run(self, script: Path, command: str) -> subprocess.CompletedProcess[str]:
        environment = {**os.environ, "SSH_ORIGINAL_COMMAND": command, "PATH": f"{script.parent / 'bin'}:{os.environ['PATH']}"}
        return subprocess.run(["bash", str(script)], env=environment, capture_output=True, text=True, check=False)

    def test_is_valid_bash(self, script: Path) -> None:
        assert subprocess.run(["bash", "-n", str(script)], check=False).returncode == 0

    def test_allowed_view_runs_its_own_command(self, script: Path) -> None:
        answer = self.run(script, "load")

        assert answer.returncode == 0 and len(answer.stdout.splitlines()) == 2      # loadavg и число ядер

    @pytest.mark.parametrize("command", ["rm -rf /", "load; id", "load extra", "container-logs x;id 5", "container-logs ../x 5", ""])
    def test_anything_else_is_denied_and_logged(self, script: Path, command: str) -> None:
        answer = self.run(script, command)

        assert answer.returncode == 2 and "not allowed" in answer.stderr
        assert "denied" in (script.parent / "bin" / "log").read_text(encoding="utf-8")

    def test_sudoers_names_only_the_root_helpers_without_wildcards(self) -> None:
        line = sudoers(VIEWS).splitlines()[1]
        commands = line.removeprefix("jericho ALL=(root) NOPASSWD: ").split(", ")

        assert commands == [f"{HELPERS}/{name}" for name in (
            "containers", "container-stats", "container-logs", "updates", "security-audit", "fail2ban", "listening-ports", "container-health",
            "oom", "service-errors", "nginx-test", "docker-disk",
        )]
        assert "*" not in line         # новый sudo шаблонов в аргументах не примет, и правильно

    def test_wrapper_calls_the_helper_and_the_helper_checks_again(self, tmp_path: Path) -> None:
        """Помощник под root не верит обёртке: аргументы проверяет сам."""
        helper = tmp_path / "container-logs"
        helper.write_text(helpers(VIEWS)["container-logs"].replace("/usr/bin/docker", "echo"), encoding="utf-8")

        def run(*arguments: str) -> int:
            return subprocess.run(["bash", str(helper), *arguments], capture_output=True, check=False).returncode

        assert f"sudo -n {HELPERS}/container-logs \"$1\" \"$2\"" in wrapper(VIEWS)
        assert run("blog", "20") == 0
        assert run("x;id", "20") == run("blog", "20 --follow") == run("blog") == 2

    def test_only_privileged_views_get_a_helper(self) -> None:
        assert sorted(helpers(VIEWS)) == [
            "container-health", "container-logs", "container-stats", "containers", "docker-disk", "fail2ban", "listening-ports",
            "nginx-test", "oom", "security-audit", "service-errors", "updates",
        ]


class TestBackground:
    """Фоновая работа на хосте: итог — в ящик бота владельцу, «готово» или «сбой» с последними строками."""

    def run(self, tmp_path: Path, *command: str) -> dict[str, object]:
        script = tmp_path / "background"
        layout = HostLayout(exchange=str(tmp_path / "exchange"), uid=os.getuid())
        text = helpers(views(["blog_backend"]), layout)["background"]
        script.write_text(text.replace("/var/log/jericho-host", str(tmp_path / "log")), encoding="utf-8")
        subprocess.run(["bash", str(script), "Перезапуск blog_backend", *command], check=True)
        [message] = (tmp_path / "exchange" / "outbox" / "new").iterdir()
        return json.loads(message.read_text(encoding="utf-8"))

    def test_success_goes_to_the_owner(self, tmp_path: Path) -> None:
        message = self.run(tmp_path, "sh", "-c", "echo шаг 1; echo готово")

        assert message == {"to": "owner", "task": "Перезапуск blog_backend", "status": "done", "title": "Перезапуск blog_backend: готово", "text": "шаг 1\nготово"}

    def test_failure_says_its_code(self, tmp_path: Path) -> None:
        message = self.run(tmp_path, "sh", "-c", "echo нет места; exit 3")

        assert (message["status"], message["title"]) == ("failed", "Перезапуск blog_backend: сбой (код 3)")

    def test_no_actions_no_background(self) -> None:
        assert "background" not in helpers(VIEWS)
