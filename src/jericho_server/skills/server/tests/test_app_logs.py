from datetime import UTC, datetime, timedelta

from jericho.core import ForeignText
from jericho.core.testing import execute

from jericho_server.skills.server.application.access import SiteData
from jericho_server.skills.server.application.app_logs import LogDigest, parse, summarize
from jericho_server.skills.server.application.host_script import wrapper
from jericho_server.skills.server.tests.fakes import FakeHost, FakeOutput
from jericho_server.skills.server.tools.app_logs import AppLogs
from jericho_server.skills.server.tools.log_records import LogRecords
from jericho_server.skills.server.tools.project_file import ProjectFile
from jericho_server.skills.server.views import APP_LOGS_VIEW, PROJECT_DOCS_VIEW, PROJECT_FILE_VIEW, views

NOON = datetime(2026, 10, 26, 12, 0, tzinfo=UTC)
OWNER = "123456789"
NO_USER = SiteData(OWNER, "")           # наблюдатель, сводка по расписанию, терминал
FROM_OWNER = SiteData(OWNER, OWNER)
FROM_GUEST = SiteData(OWNER, "777")

# Вывод вида `app-logs`, как его отдаёт хост: ошибка оплаты пишется и в payment.log, и в errors.log.
OUTPUT = """== shop UTC
> django.log [2026-10-26 09:28:33,518] WARNING django.request: Not Found: /wp-admin/setup.php
> django.log [2026-10-26 09:30:01,100] ERROR django.request: Internal Server Error: /api/payment/mono-webhook/
| Traceback (most recent call last):
|   File "/app/payment/views.py", line 40, in post
| AttributeError: 'str' object has no attribute 'HTTP_200_OK'
> django.log [2026-10-26 09:41:12,300] ERROR django.request: Internal Server Error: /api/payment/mono-webhook/
| Traceback (most recent call last):
| AttributeError: 'str' object has no attribute 'HTTP_200_OK'
> payment.log [2026-10-26 10:00:00,000] ERROR payment: Mono API request error: 403 for order 1534 of anna@example.com
> errors.log [2026-10-26 10:00:00,000] ERROR payment: Mono API request error: 403 for order 1534 of anna@example.com
> errors.log.1 [2026-10-26 08:00:00,000] ERROR django.security.DisallowedHost: Invalid HTTP_HOST header: '1.2.3.4'
# django.log WARNING 1
# django.log ERROR 2
# payment.log INFO 40
# payment.log ERROR 1
# errors.log ERROR 1
# errors.log.1 ERROR 1
@ payment.log INFO 2026-10-26 10:00:00
@ payment.log ERROR 2026-04-13 18:44:28
@ errors.log.1 ERROR 2026-10-26 08:00:00
@ errors.log ERROR 2026-10-26 10:00:00
== studio Europe/Berlin
> django.log [2026-10-26 13:00:00,000] WARNING django.request: Bad Request: /api/contact/
# django.log WARNING 1
== gallery UTC
"""


def digest(host: FakeHost) -> LogDigest:
    return LogDigest(host, UTC)


class TestParse:
    def test_records_traces_and_counts(self) -> None:
        shop, studio, empty = parse(OUTPUT)

        assert [shop.project, studio.project, empty.project] == ["shop", "studio", "gallery"]
        assert len(shop.records) == 6 and shop.records[1].cause == "AttributeError: 'str' object has no attribute 'HTTP_200_OK'"
        assert shop.counts["errors.log"] == {"ERROR": 2}       # errors.log.1 — тот же журнал
        assert shop.counts["payment.log"] == {"INFO": 40, "ERROR": 1}
        assert empty.records == [] and empty.counts == {}

    def test_time_is_moved_from_the_project_zone(self) -> None:
        """У studio TIME_ZONE — Берлин: 13:00 там — 12:00 UTC."""
        _, studio, _ = parse(OUTPUT, UTC)

        assert studio.records[0].time == datetime(2026, 10, 26, 12, 0, tzinfo=UTC)

    def test_last_record_of_each_level_even_before_the_period(self) -> None:
        """«Когда была последняя оплата?» — время есть, даже если за период записей нет; ротация — тот же файл."""
        shop = summarize(parse(OUTPUT, UTC)[0]).to_dict(8)

        assert shop["last_seen"] == {
            "payment.log": {"INFO": "26.10.2026 10:00", "ERROR": "13.04.2026 18:44"},
            "errors.log": {"ERROR": "26.10.2026 10:00"},
        }

    def test_lines_before_any_project_are_skipped(self) -> None:
        assert parse("| мусор\n> django.log [2026-10-26 09:00:00,000] ERROR x: y\n") == []


class TestSummarize:
    def test_groups_noise_and_one_record_in_two_files(self) -> None:
        summary = summarize(parse(OUTPUT)[0])
        groups, noise = summary.groups, summary.noise

        assert noise == {"404 — несуществующие адреса (боты)": 1, "запросы на чужое имя сайта (боты)": 1}
        webhook, payment = groups
        assert webhook.count == 2 and webhook.files == {"django.log"}
        assert webhook.sample.endswith("→ AttributeError: 'str' object has no attribute 'HTTP_200_OK'")
        assert payment.count == 1 and payment.files == {"payment.log", "errors.log"}

    def test_customer_data_is_masked(self) -> None:
        groups = summarize(parse(OUTPUT)[0]).groups

        assert "anna@example.com" not in str([group.to_dict() for group in groups])

    def test_same_record_twice_in_one_file_counts_twice(self) -> None:
        record = "> payment.log [2026-10-26 10:00:00,000] ERROR payment: Token required\n"

        groups = summarize(parse(f"== shop UTC\n{record}{record}")[0]).groups

        assert groups[0].count == 2

    def test_numbers_and_paths_do_not_split_a_group(self) -> None:
        lines = "".join(f"> payment.log [2026-10-26 10:0{n}:00,000] ERROR payment: order {n} failed at /api/{n}/\n" for n in range(3))

        groups = summarize(parse(f"== shop UTC\n{lines}")[0]).groups

        assert len(groups) == 1 and groups[0].count == 3

    def test_errors_go_before_warnings(self) -> None:
        shop, studio, _ = parse(OUTPUT)
        shop.records += studio.records

        assert [group.level for group in summarize(shop).groups] == ["ERROR", "ERROR", "WARNING"]


class TestView:
    def test_project_cannot_leave_the_projects_folder(self) -> None:
        view = next(view for view in views() if view.name == APP_LOGS_VIEW)

        assert not view.privileged and not view.changes
        view.check(["all", "1761480000", "all", "WARNING"])
        view.check(["gallery", "1761480000", "payment.log", "INFO"])
        for wrong in (
            ["..", "1761480000", "all", "INFO"], ["a/b", "1761480000", "all", "INFO"], [".hidden", "1", "all", "INFO"],
            ["shop", "now", "all", "INFO"], ["shop", "1761480000", "../x.log", "INFO"], ["shop", "1761480000", "all", "TRACE"], ["shop"],
        ):
            try:
                view.check(wrong)
            except ValueError:
                continue
            raise AssertionError(f"принято: {wrong}")

    def test_wrapper_checks_the_same_patterns(self) -> None:
        assert f"  {APP_LOGS_VIEW})\n" in wrapper(views())


class TestAppLogsTool:
    def test_summary_of_all_projects_for_a_day(self) -> None:
        host, foreign = FakeHost({APP_LOGS_VIEW: OUTPUT}), ForeignText()

        result = execute(AppLogs(digest(host), foreign, lambda: NOON, NO_USER), {})

        assert host.asked == [(APP_LOGS_VIEW, "all", str(int((NOON - timedelta(hours=24)).timestamp())), "all", "WARNING")]
        shop = result.data["projects"][0]  # pyright: ignore[reportIndexIssue, reportOptionalSubscript, reportUnknownVariableType]
        assert shop["problems"][0]["count"] == 2 and shop["noise"]
        assert foreign.sources == {"app_logs"}

    def test_project_without_logs_names_those_with_logs(self) -> None:
        host = FakeHost({APP_LOGS_VIEW: ""})

        result = execute(AppLogs(digest(host), ForeignText(), lambda: NOON, NO_USER), {"project": "blog"})

        assert result.error == "no_logs"

    def test_bad_project_never_reaches_the_host(self) -> None:
        host = FakeHost()

        assert execute(AppLogs(digest(host), ForeignText(), lambda: NOON, NO_USER), {"project": "../etc"}).error == "invalid_parameters"
        assert host.asked == []

    def test_host_down_is_a_refusal(self) -> None:
        assert execute(AppLogs(digest(FakeHost(down=True)), ForeignText(), lambda: NOON, NO_USER), {}).error == "host_error"


class TestLogRecords:
    def tool(self, host: FakeHost, access: SiteData = NO_USER, owner: FakeOutput | None = None) -> LogRecords:
        return LogRecords(digest(host), ForeignText(), lambda: NOON, access, owner, 4000)

    def test_records_as_written_newest_last(self) -> None:
        """Подмена хоста не фильтрует: из 6 записей shop две — шум ботов, оплата записана в двух файлах — одна."""
        host = FakeHost({APP_LOGS_VIEW: OUTPUT})

        result = execute(self.tool(host), {"project": "shop", "file": "payment.log", "level": "INFO", "limit": 2})

        assert host.asked[0][3:] == ("payment.log", "INFO")
        assert (result.data["found"], result.data["shown"], result.data["bots_skipped"]) == (3, 2, 2)
        assert str(result.data["records"]).splitlines() == [
            "django.log: [2026-10-26 09:41:12,300] ERROR django.request: Internal Server Error: /api/payment/mono-webhook/",
            "Traceback (most recent call last):",
            "AttributeError: 'str' object has no attribute 'HTTP_200_OK'",
            "payment.log, errors.log: [2026-10-26 10:00:00,000] ERROR payment: Mono API request error: 403 for order 1534 of <email>",
        ]

    def test_bots_on_request(self) -> None:
        result = execute(self.tool(FakeHost({APP_LOGS_VIEW: OUTPUT})), {"project": "shop", "bots": True, "limit": 30})

        assert (result.data["found"], result.data["bots_skipped"]) == (5, 0) and "Not Found: /wp-admin" in str(result.data["records"])

    def test_owner_gets_them_as_is_and_the_model_masked(self) -> None:
        """Аудит 27.10.2026: владелец видит всё дословно, бесплатный Gemini — нет."""
        owner = FakeOutput()

        result = execute(self.tool(FakeHost({APP_LOGS_VIEW: OUTPUT}), FROM_OWNER, owner), {"project": "shop", "limit": 2})

        (task, reply), = owner.delivered
        assert task == "log_records" and "anna@example.com" in reply.body
        assert result.data["sent_to_owner"] is True and "anna@example.com" not in str(result.data)

    def test_without_a_user_nothing_is_sent(self) -> None:
        owner = FakeOutput()

        result = execute(self.tool(FakeHost({APP_LOGS_VIEW: OUTPUT}), NO_USER, owner), {"project": "shop"})

        assert owner.delivered == [] and result.data["sent_to_owner"] is False

    def test_trace_is_kept_and_text_filters(self) -> None:
        result = execute(self.tool(FakeHost({APP_LOGS_VIEW: OUTPUT})), {"project": "shop", "contains": "http_200_ok", "limit": 1})

        assert str(result.data["records"]).endswith("\nAttributeError: 'str' object has no attribute 'HTTP_200_OK'")
        assert result.data["found"] == 2

    def test_unknown_project_is_a_refusal(self) -> None:
        assert execute(self.tool(FakeHost({APP_LOGS_VIEW: ""})), {"project": "blog"}).error == "no_logs"


class TestOwnerOnly:
    """Аудит 27.10.2026: прав по сайтам нет — журналы, записи и код сайтов видит только владелец."""

    def test_guest_gets_none_of_it_and_the_host_is_not_asked(self) -> None:
        host = FakeHost({APP_LOGS_VIEW: OUTPUT})
        tools = (
            (AppLogs(digest(host), ForeignText(), lambda: NOON, FROM_GUEST), {}),
            (LogRecords(digest(host), ForeignText(), lambda: NOON, FROM_GUEST, FakeOutput(), 4000), {"project": "shop"}),
            (ProjectFile(host, FROM_GUEST, 4000), {"project": "shop"}),
        )

        assert [execute(tool, values).error for tool, values in tools] == ["owner_only"] * 3 and host.asked == []

    def test_owner_and_scheduled_runs_pass(self) -> None:
        for access in (FROM_OWNER, NO_USER):
            assert execute(AppLogs(digest(FakeHost({APP_LOGS_VIEW: OUTPUT})), ForeignText(), lambda: NOON, access), {}).ok


class TestProjectFile:
    def test_path_from_the_trace_is_a_path_in_backend(self) -> None:
        host = FakeHost({PROJECT_FILE_VIEW: "== backend/payment/views.py\n   40  MONO_TOKEN = 'abc'\n"})

        result = execute(ProjectFile(host, NO_USER, 4000), {"project": "shop", "path": "/app/payment/views.py", "line": 40})

        assert host.asked == [(PROJECT_FILE_VIEW, "shop", "payment/views.py", "40")]
        assert "abc" not in str(result.data["text"]) and "<secret>" in str(result.data["text"])

    def test_no_path_lists_documents(self) -> None:
        host = FakeHost({PROJECT_DOCS_VIEW: "CLAUDE.md 2048\n"})

        result = execute(ProjectFile(host, NO_USER, 4000), {"project": "kitchen"})

        assert host.asked == [(PROJECT_DOCS_VIEW, "kitchen")] and result.data["documents"] == "CLAUDE.md 2048\n"

    def test_hidden_and_outside_paths_never_reach_the_host(self) -> None:
        host = FakeHost()

        for path in ("../../etc/passwd.txt", ".env", "backend/.env", "config/../../x.py", "/etc/hosts.txt", "db.sqlite3"):
            assert execute(ProjectFile(host, NO_USER, 4000), {"project": "shop", "path": path}).error == "invalid_parameters", path
        assert host.asked == []
