"""Хост через `runner` ядра: по SSH к обёртке `jericho-host` или — без SSH — на этой же машине."""

from __future__ import annotations

import shlex
from collections.abc import Sequence

from jericho.core import CommandError, CommandRunner

from jericho_server.skills.server.entities import View
from jericho_server.skills.server.protocols import HostError


class RunnerHost:
    """Вид — только из таблицы, аргументы — только по образцу: это первая линия, вторая — обёртка на хосте.

    `ssh` — начало команды SSH до хоста (`ssh -i /config/host_key … jericho@host.docker.internal`). По SSH уходит
    имя вида и аргументы, а не команда: что выполнить, решает обёртка. Пусто — вид выполняется здесь же, через
    `sh -c` с той же командой: так навык пробуют без сервера (в контейнере тогда виден контейнер, а не хост).
    """

    def __init__(self, runner: CommandRunner, views: Sequence[View], ssh: Sequence[str] = ()) -> None:
        self._runner = runner
        self._views = {view.name: view for view in views}
        self._ssh = tuple(ssh)

    def view(self, name: str, *arguments: str) -> str:
        view = self._views.get(name)
        if view is None:
            raise HostError(f"no view {name}")
        try:
            view.check(arguments)
        except ValueError as error:
            raise HostError(str(error)) from error
        command = [*self._ssh, shlex.join([name, *arguments])] if self._ssh else ["sh", "-c", view.script(), name, *arguments]
        try:
            return self._runner.run(command, reads=not view.changes, dry_answer="вхолостую: не запущено")
        except CommandError as error:
            raise HostError(str(error)) from error
