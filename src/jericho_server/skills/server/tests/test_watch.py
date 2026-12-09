import argparse
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from jericho.core import AgentReply

from jericho_server.skills.server.adapters.watch_file import WatchFile
from jericho_server.skills.server.application.app_logs import LogDigest
from jericho_server.skills.server.application.watch import Thresholds, Watch, WatchState
from jericho_server.skills.server.commands.watch import WatchCommand
from jericho_server.skills.server.entities import SiteState
from jericho_server.skills.server.tests.fakes import DISK, FakeHost, FakeSites
from jericho_server.skills.server.views import APP_LOGS_VIEW

NOON = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
CALM = {"processes": " 812 www-data 3.0 1.2 2-01:00:00 nginx\n", "disk": DISK, "containers": "blog|running|Up 3 days\n"}


class Clock:
    def __init__(self) -> None:
        self.now = NOON

    def __call__(self) -> datetime:
        return self.now


def watch(host: FakeHost, sites: FakeSites | None = None, clock: Clock | None = None) -> Watch:
    return Watch(host, sites or FakeSites(), ["example.com"], Thresholds(), clock or Clock())


def keys(state: WatchState, host: FakeHost, **kwargs: object) -> tuple[list[str], WatchState]:
    report, state = watch(host, **kwargs).check(state)  # pyright: ignore[reportArgumentType]
    return [alert.key for alert in report.alerts], state


EMPTY = WatchState({}, {})


class TestWatch:
    def test_hot_process_is_an_alert_from_the_second_check(self) -> None:
        """Всплеск — не повод; майнер грузит CPU и через десять минут."""
        first, state = keys(EMPTY, FakeHost())
        second, _ = keys(state, FakeHost())

        assert "process:4242:linuxsys" not in first and "process:4242:linuxsys" in second

    def test_restarting_container_and_full_disk(self) -> None:
        host = FakeHost({**CALM, "disk": DISK.replace("45%", "91%"), "containers": "studio_backend_1|restarting|Restarting (1)\n"})

        found, _ = keys(EMPTY, host)

        assert found == ["disk:/", "container:studio_backend_1"]

    def test_site_down_and_certificate_running_out(self) -> None:
        down = FakeSites([SiteState("example.com", error="timeout")])
        expiring = FakeSites([SiteState("example.com", 200, 90, 5)])

        assert keys(EMPTY, FakeHost(CALM), sites=down)[0] == ["site:example.com"]
        assert keys(EMPTY, FakeHost(CALM), sites=expiring)[0] == ["certificate:example.com"]

    def test_same_alert_is_repeated_only_after_an_hour(self) -> None:
        clock, host = Clock(), FakeHost({**CALM, "disk": DISK.replace("45%", "91%")})
        first, state = keys(EMPTY, host, clock=clock)
        clock.now = NOON + timedelta(minutes=10)
        again, state = keys(state, host, clock=clock)
        clock.now = NOON + timedelta(minutes=70)
        later, _ = keys(state, host, clock=clock)

        assert (first, again, later) == (["disk:/"], [], ["disk:/"])

    def test_recovery_is_said_once(self) -> None:
        _, state = keys(EMPTY, FakeHost({**CALM, "disk": DISK.replace("45%", "91%")}))

        report, state = watch(FakeHost(CALM)).check(state)
        quiet, _ = watch(FakeHost(CALM)).check(state)

        assert report.recovered == ("disk:/",) and not quiet

    def test_what_could_not_be_read_is_named_and_the_rest_is_still_checked(self) -> None:
        assert keys(EMPTY, FakeHost(down=True))[0] == ["host:processes", "host:disk", "host:containers"]
        partly = FakeHost({"disk": DISK.replace("45%", "91%")})
        assert keys(EMPTY, partly)[0] == ["disk:/"]       # пустой вывод вида — не тревога и не сбой


class Output:
    def __init__(self) -> None:
        self.delivered: list[tuple[str, AgentReply]] = []

    def deliver(self, task: str, reply: AgentReply) -> None:
        self.delivered.append((task, reply))


class TestWatchCommand:
    def test_says_something_only_when_something_is_wrong(self, tmp_path: Path) -> None:
        output, memory = Output(), WatchFile(tmp_path / "watch.json")
        calm = WatchCommand(watch(FakeHost(CALM)), memory, output)
        troubled = WatchCommand(watch(FakeHost({**CALM, "containers": "x|restarting|Restarting (3)\n"})), memory, output)

        calm.run(argparse.Namespace())
        troubled.run(argparse.Namespace())

        assert [reply.message for _, reply in output.delivered] == ["Контейнер x: restarting, Restarting (3)"]

    def test_what_was_said_is_in_the_journal(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """На «что случилось с сайтом?» после восстановления ответ есть только в журнале."""
        memory = WatchFile(tmp_path / "watch.json")
        down = WatchCommand(watch(FakeHost(CALM), FakeSites([SiteState("example.com", error="timed out")])), memory, Output())
        up = WatchCommand(watch(FakeHost(CALM)), memory, Output())

        with caplog.at_level(logging.INFO):
            down.run(argparse.Namespace())
            up.run(argparse.Namespace())

        events = [(record.levelname, record.getMessage(), record.data) for record in caplog.records]  # pyright: ignore[reportAttributeAccessIssue]
        assert events == [
            ("WARNING", "watch_alert", {"key": "site:example.com", "text": "Сайт example.com не отвечает как надо: timed out"}),
            ("INFO", "watch_recovered", {"keys": ["site:example.com"]}),
        ]

    def test_memory_survives_and_a_broken_file_is_forgotten(self, tmp_path: Path) -> None:
        memory = WatchFile(tmp_path / "watch.json")
        memory.save(WatchState({"process:1:x": 1}, {"disk:/": NOON}))

        assert memory.load() == WatchState({"process:1:x": 1}, {"disk:/": NOON})
        (tmp_path / "watch.json").write_text("{", encoding="utf-8")
        assert memory.load() == EMPTY

    def test_seen_errors_survive_and_an_old_file_still_loads(self, tmp_path: Path) -> None:
        memory = WatchFile(tmp_path / "watch.json")
        memory.save(WatchState({}, {}, {"log:shop:abc": NOON}))

        assert memory.load().errors == {"log:shop:abc": NOON}
        (tmp_path / "watch.json").write_text('{"streaks": {}, "sent": {}}', encoding="utf-8")
        assert memory.load() == EMPTY


PAYMENT = "== shop UTC\n> payment.log [2026-10-22 11:55:00,000] ERROR payment: Token required\n"
BOTS = "== shop UTC\n> django.log [2026-10-22 11:55:00,000] WARNING django.request: Not Found: /wp-login.php\n"


def log_watch(output: str, clock: Clock) -> Watch:
    host = FakeHost({**CALM, APP_LOGS_VIEW: output})
    return Watch(host, FakeSites(), ["example.com"], Thresholds(), clock, LogDigest(host, UTC))


class TestNewErrors:
    def test_a_new_error_is_said_once(self) -> None:
        clock = Clock()

        first, state = log_watch(PAYMENT, clock).check(EMPTY)
        clock.now += timedelta(minutes=10)
        second, _ = log_watch(PAYMENT, clock).check(state)

        assert [alert.text for alert in first.alerts] == ["shop: новая ошибка (1 раз) — payment: Token required"]
        assert not second

    def test_after_a_quiet_week_the_same_error_is_new_again(self) -> None:
        clock = Clock()
        _, state = log_watch(PAYMENT, clock).check(EMPTY)
        clock.now += timedelta(days=8)

        report, _ = log_watch(PAYMENT, clock).check(state)

        assert len(report.alerts) == 1

    def test_bots_and_warnings_are_not_alerts(self) -> None:
        report, state = log_watch(BOTS, Clock()).check(EMPTY)

        assert not report and state.errors == {}

    def test_logs_are_read_for_the_last_quarter_hour(self) -> None:
        host = FakeHost({**CALM, APP_LOGS_VIEW: ""})
        clock = Clock()

        Watch(host, FakeSites(), [], Thresholds(), clock, LogDigest(host, UTC)).check(EMPTY)

        assert (APP_LOGS_VIEW, "all", str(int((NOON - timedelta(minutes=15)).timestamp())), "all", "WARNING") in host.asked
