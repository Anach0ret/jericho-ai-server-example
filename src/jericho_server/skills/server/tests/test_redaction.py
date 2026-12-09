from jericho.core import ForeignText
from jericho.core.testing import execute

from jericho_server.skills.server.application.redaction import redacted
from jericho_server.skills.server.application.stats import by_memory
from jericho_server.skills.server.tests.fakes import FakeHost
from jericho_server.skills.server.tools.container_logs import ContainerLogs
from jericho_server.skills.server.tools.server_state import ServerState

LINE = (
    '198.51.100.23 - - [21/Oct/2026:23:14:39 +0200] "GET /storybook/iframe?topic=pwn&key=s3cr3t HTTP/1.1" 200 '
    "from 2001:db8::8a2e:370:7334 user=anna@example.org session=Zm9vYmFyYmF6cXV4cXV1eHF1dXhxdXV4cXV1eA"
)


class TestRedaction:
    def test_visitors_mail_and_secrets_never_reach_the_model(self) -> None:
        text = redacted(LINE)

        for secret in ("198.51.100.23", "2001:db8", "anna@example.org", "s3cr3t", "pwn", "Zm9vYmFy"):
            assert secret not in text
        assert "/storybook/iframe?topic=<…>&key=<…>" in text and "<ip>" in text and "<email>" in text and "<token>" in text

    def test_times_and_ordinary_words_stay(self) -> None:
        """Время «23:14:39» — не IPv6, путь и код ответа нужны для разбора."""
        assert "23:14:39" in redacted(LINE) and "200" in redacted(LINE) and "GET /storybook/iframe" in redacted(LINE)

    def test_logs_tool_masks_before_answering(self) -> None:
        host = FakeHost({"container-logs": LINE})

        result = execute(ContainerLogs(host, ForeignText(), 4000), {"container": "blog"})

        assert "198.51.100.23" not in str(result.data["lines"])


class TestStatsOrder:
    STATS = "studio_backend|0.10%|112.5MiB / 1.9GiB\ngallery_old_web_1|0.02%|129.2MiB / 1.9GiB\nsmall|0.00%|900KiB / 1.9GiB\njericho_inbox_1|0.30%|127.6MiB / 256MiB"

    def test_biggest_memory_first(self) -> None:
        assert [line.split("|")[0] for line in by_memory(self.STATS).splitlines()] == [
            "gallery_old_web_1", "jericho_inbox_1", "studio_backend", "small",
        ]

    def test_tool_sorts_container_stats_only(self) -> None:
        host = FakeHost({"container-stats": self.STATS, "memory": "b\na"})

        stats = execute(ServerState(host, 4000), {"what": "container-stats"}).data["result"]
        memory = execute(ServerState(host, 4000), {"what": "memory"}).data["result"]

        assert str(stats).startswith("gallery_old_web_1") and memory == "b\na"

    def test_unreadable_lines_go_last_as_they_were(self) -> None:
        assert by_memory("x|1%|??\na|1%|1MiB") == "a|1%|1MiB\nx|1%|??"


class TestPaymentData:
    """Аудит 27.10.2026: в журналах оплат — телефоны, карты, IBAN; даты, время, номера заказов и счетов — не трогать."""

    def test_phones_cards_and_iban_are_masked(self) -> None:
        text = "звонок +380 67 123 45 67, 0671234567, +49 (151) 234-5678; карта 4111 1111 1111 1111; IBAN UA21 3223 1300 0002 6007 2335 6600 1"

        assert redacted(text) == "звонок <phone>, <phone>, <phone>; карта <card>; IBAN <iban>"

    def test_dates_orders_and_invoices_stay(self) -> None:
        text = "[2026-10-26 09:28:33,518] Order #20 – 1299.00 UAH – Invoice ID: 260405DYXGD4g41cfHGM; заказ 1234567890123; epoch 1792941980"

        assert redacted(text) == text
