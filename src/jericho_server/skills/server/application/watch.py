"""Проверка «всё ли в порядке» — кодом, без модели: пороги из настроек, тревога — только об отклонении.

Модель для тревог не нужна: дёшево, предсказуемо и работает, даже если API модели недоступен. Одна и та же тревога
повторяется не чаще `repeat`; когда отклонение ушло — одно сообщение «снова в норме».

Ошибки в журналах приложений — события, а не состояние: тревога — о **новой** ошибке (такой не было `LOG_MEMORY`),
повторы той же — молча, «снова в норме» для них нет.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from jericho_server.skills.server.application.app_logs import LogDigest
from jericho_server.skills.server.entities import Alert
from jericho_server.skills.server.protocols import Host, HostError, Sites


@dataclass(frozen=True, slots=True)
class Thresholds:
    cpu_percent: float = 80.0     # процесс выше этого две проверки подряд — тревога (майнер нашёлся бы так)
    disk_percent: int = 85
    certificate_days: int = 14
    repeat: timedelta = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class WatchState:
    """Что помнится между проверками: кто сколько раз подряд грузил CPU, когда о чём уже сказано и когда последний
    раз видели каждую ошибку журналов."""

    streaks: Mapping[str, int]
    sent: Mapping[str, datetime]
    errors: Mapping[str, datetime] = field(default_factory=dict[str, datetime])


@dataclass(frozen=True, slots=True)
class Report:
    """Итог проверки: о чём сказать сейчас и что снова в норме."""

    alerts: tuple[Alert, ...]
    recovered: tuple[str, ...]      # ключи тревог, которых больше нет

    def __bool__(self) -> bool:
        return bool(self.alerts or self.recovered)


class Watch:
    _CONTAINER_TROUBLE = re.compile(r"restarting|unhealthy|dead", re.IGNORECASE)
    LOG_WINDOW = timedelta(minutes=15)      # проверка — раз в 10 минут: окно с запасом, повтор отсеет память
    LOG_MEMORY = timedelta(days=7)          # ошибка, которой не было неделю, — снова новая

    def __init__(
        self, host: Host, sites: Sites, site_names: Sequence[str], thresholds: Thresholds, now: Callable[[], datetime],
        logs: LogDigest | None = None,
    ) -> None:
        self._host = host
        self._sites = sites
        self._site_names = tuple(site_names)
        self._thresholds = thresholds
        self._now = now
        self._logs = logs

    def check(self, state: WatchState) -> tuple[Report, WatchState]:
        """Отклонения сейчас, с учётом прошлого: что сказать, что снова в норме, что помнить к следующей проверке."""
        found, streaks = self._findings(state.streaks)
        now = self._now()
        due = tuple(alert for alert in found if self._due(state.sent.get(alert.key), now))
        active = {alert.key for alert in found}
        recovered = tuple(sorted(key for key in state.sent if key not in active))
        sent = {**{key: time for key, time in state.sent.items() if key in active}, **{alert.key: now for alert in due}}
        fresh, errors = self._new_errors(state.errors, now)
        return Report((*due, *fresh), recovered), WatchState(streaks, sent, errors)

    def _new_errors(self, errors: Mapping[str, datetime], now: datetime) -> tuple[list[Alert], dict[str, datetime]]:
        """Ошибки журналов за окно: новая — тревога; каждая увиденная — в память с этим временем.

        Хост не ответил — молча: о связи с хостом уже скажет тревога о видах выше.
        """
        remembered = {key: time for key, time in errors.items() if now - time < self.LOG_MEMORY}
        if self._logs is None:
            return [], remembered
        try:
            summaries = self._logs.since(now - self.LOG_WINDOW)
        except HostError:
            return [], remembered
        alerts: list[Alert] = []
        for summary in summaries:
            for group in summary.errors:
                key = f"log:{summary.project}:{hashlib.sha1(group.key.encode()).hexdigest()[:12]}"
                if key not in remembered:
                    alerts.append(Alert(key, f"{summary.project}: новая ошибка ({group.count} раз) — {group.logger}: {group.sample}"))
                remembered[key] = now
        return alerts, remembered

    def _findings(self, streaks: Mapping[str, int]) -> tuple[list[Alert], dict[str, int]]:
        """Каждый вид — отдельно: не узнали один, остальные всё равно проверены, а тревога называет, что не узнано."""
        alerts: list[Alert] = []
        outputs: dict[str, str] = {}
        for view in ("processes", "disk", "containers"):
            try:
                outputs[view] = self._host.view(view)
            except HostError as error:
                alerts.append(Alert(f"host:{view}", f"Не узнать {view} на хосте: {error}"))
        hot, streaks_now = self._hot_processes(outputs.get("processes", ""), streaks)
        alerts += [*hot, *self._full_disks(outputs.get("disk", "")), *self._troubled_containers(outputs.get("containers", ""))]
        return [*alerts, *self._sites_alerts()], streaks_now

    def _hot_processes(self, processes: str, streaks: Mapping[str, int]) -> tuple[list[Alert], dict[str, int]]:
        """`ps` — pid, user, pcpu, pmem, etime, comm. Тревога — со второй проверки подряд: всплеск — не повод."""
        current: dict[str, int] = {}
        alerts: list[Alert] = []
        for line in processes.splitlines():
            parts = line.split()
            if len(parts) < 6 or not self._number(parts[2]) or float(parts[2]) < self._thresholds.cpu_percent:
                continue
            key = f"process:{parts[0]}:{parts[5]}"
            current[key] = streaks.get(key, 0) + 1
            if current[key] >= 2:
                alerts.append(Alert(key, f"Процесс {parts[5]} (pid {parts[0]}, {parts[1]}) грузит CPU на {parts[2]} % уже {current[key]} проверки подряд"))
        return alerts, current

    def _full_disks(self, disks: str) -> list[Alert]:
        """`df --output=target,size,used,avail,pcent`: последний столбец — «91%»."""
        alerts: list[Alert] = []
        for line in disks.splitlines()[1:]:
            parts = line.split()
            used = parts[-1].rstrip("%") if parts else ""
            if used.isdigit() and int(used) >= self._thresholds.disk_percent:
                alerts.append(Alert(f"disk:{parts[0]}", f"Диск {parts[0]} занят на {used} % (свободно {parts[3]})"))
        return alerts

    def _troubled_containers(self, containers: str) -> list[Alert]:
        """`docker ps -a` — имя | состояние | статус."""
        alerts: list[Alert] = []
        for line in containers.splitlines():
            name, _, rest = line.partition("|")
            if self._CONTAINER_TROUBLE.search(rest):
                alerts.append(Alert(f"container:{name}", f"Контейнер {name}: {rest.replace('|', ', ')}"))
        return alerts

    def _sites_alerts(self) -> list[Alert]:
        alerts: list[Alert] = []
        for state in map(self._sites.check, self._site_names):
            if not state.answers:
                problem = state.error or f"HTTP {state.status}"
                alerts.append(Alert(f"site:{state.site}", f"Сайт {state.site} не отвечает как надо: {problem}"))
            elif state.days_left is not None and state.days_left < self._thresholds.certificate_days:
                alerts.append(Alert(f"certificate:{state.site}", f"Сертификат {state.site} кончается через {state.days_left} дн"))
        return alerts

    def _due(self, last: datetime | None, now: datetime) -> bool:
        """Говорить ли снова: о новом — да, об уже сказанном — когда прошло `repeat`."""
        return last is None or now - last >= self._thresholds.repeat

    @staticmethod
    def _number(text: str) -> bool:
        return re.fullmatch(r"\d+(\.\d+)?", text) is not None
