from datetime import UTC, datetime
from typing import Any

from jericho.core import ForeignText
from jericho.core.testing import execute

from jericho_server.skills.server.entities import SiteState
from jericho_server.skills.server.tests.fakes import FakeHost, FakeSites
from jericho_server.skills.server.tools.access_logs import AccessLogs
from jericho_server.skills.server.tools.check_sites import CheckSites
from jericho_server.skills.server.tools.container_logs import ContainerLogs
from jericho_server.skills.server.tools.server_state import ServerState


class TestServerState:
    def test_reads_one_view_and_cuts_long_output(self) -> None:
        host = FakeHost({"memory": "x" * 500})

        result = execute(ServerState(host, max_chars=200), {"what": "memory"})

        assert host.asked == [("memory",)] and result.data == {"what": "memory", "result": "x" * 200}

    def test_unknown_view_never_reaches_the_host(self) -> None:
        host = FakeHost()

        assert execute(ServerState(host, 4000), {"what": "reboot"}).error == "invalid_parameters" and host.asked == []

    def test_host_down_is_a_refusal_not_invented_numbers(self) -> None:
        assert execute(ServerState(FakeHost(down=True), 4000), {"what": "load"}).error == "host_error"


class TestContainerLogs:
    def test_logs_are_foreign_text(self) -> None:
        """В журнале — запросы посетителей: дальнейшие действия фразы идут строже."""
        host, foreign = FakeHost({"container-logs": "GET /storybook 200"}), ForeignText()

        result = execute(ContainerLogs(host, foreign, 4000), {"container": "blog", "lines": 20})

        assert host.asked == [("container-logs", "blog", "20")] and result.data["lines"] == "GET /storybook 200"
        assert foreign.sources == {"container_logs"}

    def test_container_name_must_be_plain(self) -> None:
        host = FakeHost()

        assert execute(ContainerLogs(host, ForeignText(), 4000), {"container": "x; rm -rf /"}).error == "invalid_parameters"
        assert host.asked == []


class TestCheckSites:
    def test_each_site_from_the_settings(self) -> None:
        sites = FakeSites([SiteState("down.example", error="ConnectionRefusedError: refused")])

        result = execute(CheckSites(sites, ["ok.example", "down.example"]), {})

        assert result.data["sites"] == [
            {"site": "ok.example", "status": 200, "ms": 120, "certificate_days": 60},
            {"site": "down.example", "error": "ConnectionRefusedError: refused"},
        ]

    def test_no_sites_is_said_plainly(self) -> None:
        assert execute(CheckSites(FakeSites(), []), {}).error == "no_sites"


class TestSiteInfo:
    SITES = ("example.com", "shop.example.com")

    def test_asks_the_host_view_for_a_listed_site(self) -> None:
        from jericho_server.skills.server.tools.site_info import SiteInfo

        host = FakeHost({"site-info": "nginx:\n  shop.example.com — включён 2026-01-21 12:48:47"})

        result = execute(SiteInfo(host, self.SITES, 4000), {"site": "shop.example.com"})

        assert result.ok and "2026-01-21" in str(result.data["result"])
        assert host.asked == [("site-info", "shop.example.com")]

    def test_unlisted_site_never_reaches_the_host(self) -> None:
        from jericho_server.skills.server.tools.site_info import SiteInfo

        host = FakeHost()

        assert execute(SiteInfo(host, self.SITES, 4000), {"site": "evil.example; rm -rf /"}).error == "invalid_parameters"
        assert host.asked == []


class TestSiteInfoView:
    def test_view_accepts_only_listed_sites_and_runs_under_root(self) -> None:
        from jericho_server.skills.server.views import views

        view = next(view for view in views(sites=("example.com",)) if view.name == "site-info")

        assert view.privileged and not view.changes
        view.check(["example.com"])
        for wrong in (["demo.example.com"], ["example.com; id"], []):
            try:
                view.check(wrong)
            except ValueError:
                continue
            raise AssertionError(f"принято: {wrong}")

    def test_no_sites_no_view(self) -> None:
        from jericho_server.skills.server.views import views

        assert "site-info" not in [view.name for view in views()]


ACCESS = """files /var/log/nginx/shop-access.log
requests 1905
monitor 146
bots 239
missing 1190
status 4xx 1420
status 2xx 223
path 118 /
404 17 /wordpress
agent 900 Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36
404 3 /reset/a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8
net 818 45.148.10.*
hour 01.11 13:00 487"""


class TestSiteProtection:
    SITES = ("example.com", "shop.example.com")

    def test_reads_what_is_configured_with_addresses_masked(self) -> None:
        """Журнал 02.11.2026: «лимиты не настроены» без проверки — теперь строки самого конфига."""
        from jericho_server.skills.server.tools.site_protection import SiteProtection

        host = FakeHost({"site-protection": "shop — строки про защиту:\n  70: limit_req zone=one burst=20 nodelay;\n  86: allow 203.0.113.7;"})

        result = execute(SiteProtection(host, self.SITES, 4000), {"site": "shop.example.com"})

        assert host.asked == [("site-protection", "shop.example.com")]
        assert "limit_req zone=one" in str(result.data["result"]) and "203.0.113.7" not in str(result.data["result"])

    def test_unlisted_site_never_reaches_the_host(self) -> None:
        from jericho_server.skills.server.tools.site_protection import SiteProtection

        host = FakeHost()

        assert execute(SiteProtection(host, self.SITES, 4000), {"site": "evil.example"}).error == "invalid_parameters"
        assert host.asked == []


class TestAccessLogs:
    SITES = ("shop.example.com",)

    NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)

    def tool(self, host: FakeHost, foreign: ForeignText | None = None) -> AccessLogs:
        return AccessLogs(host, self.SITES, foreign or ForeignText(), lambda: self.NOW)

    def test_summary_is_laid_out_by_fields_and_since_is_computed_from_hours(self) -> None:
        host = FakeHost({"access-logs": ACCESS})

        result = execute(self.tool(host), {"site": "shop.example.com", "hours": 24})

        assert host.asked == [("access-logs", "shop.example.com", str(int(datetime(2026, 11, 1, 12, tzinfo=UTC).timestamp())))]
        assert (result.data["requests"], result.data["bots"], result.data["status"]) == (1905, 239, {"4xx": 1420, "2xx": 223})
        assert result.data["not_found_total"] == 1190      # 404 — часть 4xx: «75 % — 404» было бы неправдой
        assert result.data["networks"] == [(818, "45.148.10.*")] and result.data["not_found"][0] == (17, "/wordpress")  # pyright: ignore[reportIndexIssue]
        assert result.data["by_hour"] == {"01.11 13:00": 487} and result.data["hours"] == 24

    def test_browser_versions_are_not_mistaken_for_addresses_but_tokens_are_masked(self) -> None:
        """02.11.2026: маска показала «Chrome/<ip>» вместо «Chrome/131.0.0.0»."""
        result = execute(self.tool(FakeHost({"access-logs": ACCESS})), {"site": "shop.example.com"})

        assert "Chrome/131 Safari/537" in str(result.data["agents"]) and "<ip>" not in str(result.data["agents"])
        assert (3, "/reset/<token>") in result.data["not_found"]  # pyright: ignore[reportOperatorIssue]

    def test_paths_and_agents_are_foreign_text(self) -> None:
        """Пути и агенты пишут посторонние: указание в User-Agent не должно стать командой."""
        foreign = ForeignText()

        execute(self.tool(FakeHost({"access-logs": ACCESS}), foreign), {"site": "shop.example.com"})

        assert foreign.sources == {"access_logs"}



# Вывод вида `garbage` на синтетических данных — случаи переписки 04–09.11.2026 (задача 102).
GARBAGE_OUTPUT = """== docker: образы без тега
582b616ac861 209MB 6 days ago
== docker: образы без контейнеров
shop-bot:7e5f090 | 180MB | 3 weeks ago
jericho-server:aa915fa | 320MB | 5 days ago
shop_frontend:latest | 90MB | 2 weeks ago
== docker: тома без контейнеров
shop_media | проект shop | создан 2026-03-01 | 1,2G
== docker: остановленные контейнеры
stats_db | postgres:16 | Exited (0) 3 weeks ago
== docker: занято и можно освободить
Images: 4GB, можно освободить 2.1GB (52%)
== nginx: включённые сайты, за которыми никто не слушает
stats.example → порт 9001: никто не слушает (посетители получают 502)
== nginx: конфиги в sites-available, которые не включены
demo.example.site-backup | изменён 2026-10-19
shop.example.bak.2026-10-01-190828 | изменён 2026-10-01
== сертификаты, для которых нет сайта
old.example | до Dec  1 10:00:00 2026 GMT
== журналы
Archived and active journals take up 1.1G in the file system.
120 МБ /var/log/btmp.1
== пакеты
кеш apt: 210M
== проекты, к которым не ведёт ни сайт, ни контейнер
legacy | 40M | изменён 2026-05-02"""


def _garbage(output: str = GARBAGE_OUTPUT, max_chars: int = 4000) -> tuple[FakeHost, list[dict[str, Any]]]:
    from jericho_server.skills.server.application.garbage import GarbageTriage
    from jericho_server.skills.server.tools.server_garbage import ServerGarbage

    host = FakeHost({"garbage": output})
    findings: list[dict[str, Any]] = execute(ServerGarbage(host, GarbageTriage(max_chars)), {}).data["findings"]  # pyright: ignore[reportAssignmentType]
    return host, findings


def _verdict(findings: list[dict[str, Any]], needle: str) -> str:
    return next(str(found["verdict"]) for found in findings if any(needle in str(item) for item in found["items"]))


def _sections_seen(findings: list[dict[str, Any]]) -> set[str]:
    return {str(found["section"]) for found in findings}


class TestServerGarbage:
    def test_reads_the_garbage_view_and_deletes_nothing(self) -> None:
        """02.11.2026: 4 ГБ мусора нашлось руками — теперь одной ручкой; удалять ей нечем, советы — владельцу."""
        host, findings = _garbage()

        assert host.asked == [("garbage",)] and _verdict(findings, "582b616ac861") == "removable"

    def test_backup_disabled_config_and_volume_are_not_proven_garbage(self) -> None:
        """Задача 102: в бэкапе конфига nginx хранился конфиг другого сайта — бэкап, выключенный конфиг, том, мёртвый порт,
        остановленный контейнер, сертификат и проект без сайта — «выясни назначение», а не мусор, и причина видна."""
        _, findings = _garbage()

        for needle in ("site-backup", "shop.example.bak", "shop_media", "stats_db", "порт 9001", "old.example", "legacy"):
            assert _verdict(findings, needle) == "check_purpose", needle
        backup = next(found for found in findings if found["section"].startswith("nginx: конфиги"))
        assert "единственной записью настроек" in str(backup["why"])

    def test_rollback_image_is_kept_and_build_image_rebuilds(self) -> None:
        _, findings = _garbage()

        assert _verdict(findings, "jericho-server:aa915fa") == "kept"
        assert _verdict(findings, "shop_frontend") == "removable" and _verdict(findings, "shop-bot") == "removable"

    def test_unknown_section_gets_the_most_careful_verdict(self) -> None:
        _, findings = _garbage("== что-то новое\nstrange | 1G")

        assert findings[0]["verdict"] == "check_purpose" and "не размечен" in str(findings[0]["why"])

    def test_empty_section_stays_visible_as_clean(self) -> None:
        _, findings = _garbage("== docker: тома без контейнеров\n== пакеты\nкеш apt: 1M")

        assert findings[0] == {
            "section": "docker: тома без контейнеров", "verdict": "check_purpose", "why": findings[0]["why"], "items": [],
        }

    def test_lines_over_the_budget_are_counted_not_dropped_silently(self) -> None:
        from jericho_server.skills.server.application.garbage import SECTIONS

        section = "docker: образы без тега"
        _, findings = _garbage(f"== {section}\n" + "\n".join(f"{n:012d} 1MB" for n in range(10)), len(section) + len(SECTIONS[section].why) + 48)

        assert len(findings[0]["items"]) == 3 and findings[0]["omitted"] == 7

    def test_section_and_reason_count_against_the_budget(self) -> None:
        """Ревью 11.11.2026: бюджет считал только строки — 3601 знак при max_chars=200."""
        _, findings = _garbage(max_chars=1500)

        text = sum(len(found["section"]) + len(found["why"]) + sum(len(item) for item in found["items"]) for found in findings)
        assert text <= 1500 and any(found.get("omitted") for found in findings)

    def test_tiny_budget_keeps_every_verdict_and_counts_all_lines(self) -> None:
        """Повтор ревью 11.11.2026: при max_chars меньше служебного текста строки не отдаются, но ни одна не теряется молча."""
        _, findings = _garbage(max_chars=200)

        lines = sum(1 for line in GARBAGE_OUTPUT.splitlines() if line.strip() and not line.startswith("== "))
        assert all(not found["items"] for found in findings) and sum(found.get("omitted", 0) for found in findings) == lines
        assert _sections_seen(findings) == {line[3:] for line in GARBAGE_OUTPUT.splitlines() if line.startswith("== ")}

    def test_untagged_image_in_use_by_a_container_is_not_listed(self) -> None:
        """Ревью 11.11.2026: «без тега» — не «без контейнера»: после пересборки старый образ ещё может работать."""
        from jericho_server.skills.server.views import GARBAGE

        untagged = GARBAGE.split('echo "== docker: образы без контейнеров"')[0]
        assert "dangling=true" in untagged and "ancestor=$id" in untagged

    def test_every_section_of_the_view_has_a_rule(self) -> None:
        """Новый раздел в виде без правила получил бы осторожный вердикт — но лучше, чтобы его разметили явно."""
        import re

        from jericho_server.skills.server.application.garbage import SECTIONS
        from jericho_server.skills.server.views import GARBAGE

        assert set(re.findall(r'^echo "== (.+)"$', GARBAGE, re.MULTILINE)) == set(SECTIONS)

    def test_view_only_reads(self) -> None:
        from jericho_server.skills.server.views import GARBAGE_VIEW, views

        garbage = next(view for view in views() if view.name == GARBAGE_VIEW)

        assert not garbage.changes and garbage.privileged
        assert all(word not in garbage.command for word in ("docker rmi", "docker rm ", "volume rm", "rm -", "apt-get clean", "certbot delete"))


class TestSecurityAudit:
    REPORT = (
        "hardening_index=64\n== warnings\n== suggestions\nSSH-7408|Consider hardening SSH configuration|MaxAuthTries (6 --> 3)|-|\n"
        "SSH-7408|Consider hardening SSH configuration|MaxSessions (10 --> 2)|-|\nPKGS-7370|Install debsums|-|-|\n"
        "FIRE-4513|Check iptables for unused rules|-|-|"
    )

    def test_login_changing_advice_comes_with_the_access_warning(self) -> None:
        """Задача 102: `MaxSessions 2` пересказан рецептом — а этим SSH ходит сам ассистент."""
        result = execute(ServerState(FakeHost({"security-audit": self.REPORT}), 4000), {"what": "security-audit"})

        risk: dict[str, Any] = result.data["access_risk"]  # pyright: ignore[reportAssignmentType]
        assert risk["tests"] == ["FIRE-4513", "SSH-7408"] and "консоль VPS" in risk["why"] and "sshd -t" in risk["why"]

    def test_no_login_advice_no_warning(self) -> None:
        result = execute(ServerState(FakeHost({"security-audit": "== suggestions\nPKGS-7370|Install debsums|-|-|"}), 4000), {"what": "security-audit"})

        assert "access_risk" not in result.data

    def test_ssh_service_start_comes_before_the_report(self) -> None:
        """Uptime хоста о перезапуске sshd не говорит. Ревью 11.11.2026: блок SSH стоял после 50 советов и срезался
        обрезкой, а без отчёта до него не доходило — теперь он первый: до проверки отчёта и до обрезки с конца."""
        from jericho_server.skills.server.views import SECURITY_AUDIT

        assert SECURITY_AUDIT.index("ActiveEnterTimestamp") < SECURITY_AUDIT.index("lynis-report.dat")

    def test_ssh_service_start_survives_a_long_report(self) -> None:
        output = "== ssh\nId=ssh.service\nActiveEnterTimestamp=Mon 2026-11-09 03:12:00 UTC\n== suggestions\n" + "\n".join(
            f"PKGS-{n:04d}|Install something useful for hardening|-|-|" for n in range(50)
        )

        result = execute(ServerState(FakeHost({"security-audit": output}), 4000), {"what": "security-audit"})

        assert len(output) > 2000 and "ActiveEnterTimestamp=Mon 2026-11-09" in str(result.data["result"])


class TestLoadHistory:
    def test_asks_the_day_by_days_ago(self) -> None:
        """«Что было вчера в 15:00» — `server_state` видит только «сейчас»; история — sysstat по часам."""
        from jericho_server.skills.server.tools.load_history import LoadHistory

        host = FakeHost({"load-history": "day 01.11.2026, cores 2\nhour 15:00 load 0.42 peak 1.10 cpu 12.0% iowait 0.1% steal 0.0% mem 61.0%"})

        result = execute(LoadHistory(host, 4000), {"days_ago": 1})

        assert host.asked == [("load-history", "1")] and "hour 15:00" in str(result.data["result"])

    def test_history_is_a_month_at_most(self) -> None:
        from jericho_server.skills.server.views import LOAD_HISTORY_VIEW, views

        history = next(view for view in views() if view.name == LOAD_HISTORY_VIEW)

        assert history.arguments[0].accepts("27") and not history.arguments[0].accepts("28; id")


class TestUpdatesOnlyList:
    def test_needrestart_never_restarts(self) -> None:
        """needrestart без `-r l` в пакетном режиме может перезапустить службы сам — а вид только читает."""
        from jericho_server.skills.server.views import views

        updates = next(view for view in views() if view.name == "updates")

        assert "needrestart -b -r l" in updates.command and updates.privileged and not updates.changes
