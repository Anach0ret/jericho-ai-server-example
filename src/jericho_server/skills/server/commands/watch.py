"""Команда `watch` — проверка порогов по расписанию, без модели. Говорит, только если что-то не так."""

from __future__ import annotations

import argparse
import logging

from jericho.core import AgentReply, Output, ReplyStatus

from jericho_server.skills.server.adapters.watch_file import WatchFile
from jericho_server.skills.server.application.watch import Report, Watch

logger = logging.getLogger(__name__)


class WatchCommand:
    name = "watch"
    help = "проверить пороги (CPU, диск, контейнеры, сайты, сертификаты), новые ошибки в журналах приложений и сообщить владельцу об отклонениях — без модели"

    def __init__(self, watch: Watch, memory: WatchFile, output: Output) -> None:
        self._watch = watch
        self._memory = memory
        self._output = output

    def configure(self, parser: argparse.ArgumentParser) -> None:
        pass

    def run(self, args: argparse.Namespace) -> None:
        report, state = self._watch.check(self._memory.load())
        self._memory.save(state)
        if report:
            self._journal(report)
            self._output.deliver(self.name, self._reply(report))

    @staticmethod
    def _journal(report: Report) -> None:
        """Сказанное владельцу — и в журнал: на «что это было?» ассистент ответит по записи, а не по нынешнему состоянию.
        Тревога — WARNING: её находит `read_journal(kind="errors")`."""
        for alert in report.alerts:
            logger.warning("watch_alert", extra={"data": {"key": alert.key, "text": alert.text}})
        if report.recovered:
            logger.info("watch_recovered", extra={"data": {"keys": list(report.recovered)}})

    @staticmethod
    def _reply(report: Report) -> AgentReply:
        if not report.alerts:
            return AgentReply(ReplyStatus.DONE, "Снова в норме: " + ", ".join(report.recovered))
        title = report.alerts[0].text if len(report.alerts) == 1 else f"Тревог: {len(report.alerts)} — {report.alerts[0].text}"
        lines = [f"- {alert.text}" for alert in report.alerts]
        if report.recovered:
            lines.append("Снова в норме: " + ", ".join(report.recovered))
        return AgentReply(ReplyStatus.DONE, title, "\n".join(lines))
