"""Подмены навыка: хост с заданными ответами видов и сайты с заданными состояниями."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from jericho.core import AgentReply

from jericho_server.skills.server.entities import SiteState
from jericho_server.skills.server.protocols import HostError

PROCESSES = "  812 www-data  3.0  1.2  2-01:00:00 nginx\n 4242 nobody   95.5  0.3       05:12 linuxsys\n"
DISK = "Mounted on  Size  Used Avail Use%\n/            38G   17G   21G  45%\n/boot       974M  200M  700M  21%\n"
CONTAINERS = "blog|running|Up 3 days\nstudio_backend_1|restarting|Restarting (1) 5 seconds ago\n"


class FakeHost:
    def __init__(self, outputs: Mapping[str, str] | None = None, down: bool = False) -> None:
        self.asked: list[tuple[str, ...]] = []
        self._outputs = dict(outputs or {"processes": PROCESSES, "disk": DISK, "containers": CONTAINERS})
        self._down = down

    def view(self, name: str, *arguments: str) -> str:
        self.asked.append((name, *arguments))
        if self._down:
            raise HostError("ssh: connect to host host.docker.internal port 22: Connection refused")
        return self._outputs.get(name, "")


class FakeSites:
    def __init__(self, states: Sequence[SiteState] = ()) -> None:
        self._states = {state.site: state for state in states}

    def check(self, site: str) -> SiteState:
        return self._states.get(site, SiteState(site, 200, 120, 60))


class Runner:
    def __init__(self, answer: str = "ok") -> None:
        self.commands: list[list[str]] = []
        self._answer = answer

    def run(self, command: Sequence[str], stdin: str | None = None, *, reads: bool = False, dry_answer: str = "") -> str:
        self.commands.append(list(command))
        return self._answer

    def launch(self, command: Sequence[str]) -> None:
        pass


class FakeOutput:
    """Ящик бота владельцу: что ему ушло."""

    def __init__(self) -> None:
        self.delivered: list[tuple[str, AgentReply]] = []

    def deliver(self, task: str, reply: AgentReply) -> None:
        self.delivered.append((task, reply))
