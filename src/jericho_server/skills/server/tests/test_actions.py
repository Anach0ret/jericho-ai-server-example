from jericho.core import ConfirmationGate
from jericho.core.testing import Confirmations, execute, say_yes
from jericho.core.tools.dispatcher import ToolDispatcher
from jericho.core.tools.middleware import Journal, Refusals
from jericho.core.tools.policy import RiskPolicy

from jericho_server.skills.server.adapters.host import RunnerHost
from jericho_server.skills.server.protocols import HostError
from jericho_server.skills.server.tests.fakes import FakeHost, Runner
from jericho_server.skills.server.tools.host_actions import DeploySite, RestartContainer
from jericho_server.skills.server.views import views

CONTAINERS = ("blog_backend", "flame_web_1")


class BusyHost(FakeHost):
    def view(self, name: str, *arguments: str) -> str:
        raise HostError("Failed to start transient service unit: Unit jericho-deploy-blog.service already exists.")


def dispatcher(gate: ConfirmationGate) -> ToolDispatcher:
    """Как в работе: со слоями и политикой риска — она и спрашивает «да»."""
    return ToolDispatcher([Journal, Refusals], policy=RiskPolicy(gate))


class TestRestartContainer:
    def test_restarts_only_after_yes_from_the_next_phrase(self) -> None:
        confirmations, host = Confirmations(), FakeHost()
        asking = ConfirmationGate(confirmations, "run-1")

        first = dispatcher(asking).call(RestartContainer(host, CONTAINERS), {"container": "blog_backend"})

        assert first.error == "needs_confirm" and host.asked == []
        assert confirmations.pending() is not None and confirmations.pending().summary == "перезапустить контейнер blog_backend"  # pyright: ignore[reportOptionalMemberAccess]
        answering = ConfirmationGate(confirmations, "run-2")
        assert say_yes(answering, RestartContainer(host, CONTAINERS)).ok
        assert host.asked == [("container-restart", "blog_backend")]

    def test_never_without_a_human(self) -> None:
        """По расписанию «да» сказать некому: каркас отказывает, хост не трогается."""
        host = FakeHost()
        nobody = ConfirmationGate(Confirmations(), "run-1", attended=False)

        assert dispatcher(nobody).call(RestartContainer(host, CONTAINERS), {"container": "blog_backend"}).error == "nobody_to_ask"
        assert host.asked == []

    def test_only_listed_containers(self) -> None:
        host = FakeHost()

        assert execute(RestartContainer(host, CONTAINERS), {"container": "jericho_inbox_1"}).error == "invalid_parameters"
        assert host.asked == []


class TestDeploySite:
    def test_started_in_the_background(self) -> None:
        host = FakeHost()

        result = execute(DeploySite(host, ["blog"]), {"site": "blog"})

        assert result.ok and host.asked == [("site-deploy", "blog")] and "отдельным сообщением" in str(result.data["detail"])

    def test_second_deploy_of_the_same_site_is_refused_plainly(self) -> None:
        result = execute(DeploySite(BusyHost(), ["blog"]), {"site": "blog"})

        assert result.error == "not_started" and "уже идёт" in str(result.data["detail"])


class TestActionsOnTheHost:
    def test_action_is_not_run_in_dry_mode(self) -> None:
        """Действие — не чтение: `runner` вхолостую его не выполняет (reads=False)."""
        calls: list[bool] = []

        class Recording(Runner):
            def run(self, command, stdin=None, *, reads=False, dry_answer=""):  # pyright: ignore[reportIncompatibleMethodOverride, reportMissingParameterType]
                calls.append(reads)
                return ""

        host = RunnerHost(Recording(), views(CONTAINERS, ["blog"]), ("ssh", "jericho@host"))
        host.view("memory")
        host.view("container-restart", "blog_backend")

        assert calls == [True, False]

    def test_wrapper_lets_through_only_listed_names(self) -> None:
        restart = next(view for view in views(CONTAINERS) if view.name == "container-restart")

        assert restart.arguments[0].accepts("flame_web_1") and not restart.arguments[0].accepts("jericho_inbox_1")
        assert not restart.arguments[0].accepts("blog_backendX")
