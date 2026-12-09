import json
from pathlib import Path

from jericho_bot.exchange import Exchange
from jericho_bot.relay import Relay, split

RELAY = Relay(owner=1, allowed=frozenset({1, 2}))


class TestRequest:
    def test_allowed_user_writes_a_request(self) -> None:
        request = RELAY.request(2, 200, "  что с сервером?  ")

        assert request is not None and (request["user"], request["chat"], request["text"]) == (2, 200, "что с сервером?")

    def test_stranger_empty_and_too_long_are_dropped(self) -> None:
        assert RELAY.request(3, 300, "привет") is None
        assert RELAY.request(1, 100, "   ") is None
        assert RELAY.request(1, 100, "я" * 2001) is None


class TestOutgoing:
    def test_reply_goes_to_its_chat_with_a_mark(self) -> None:
        [part] = RELAY.outgoing({"id": "x", "chat": "200", "status": "done", "title": "Всё в порядке", "text": "диск 45 %"})

        assert (part.chat, part.text, part.ask) == (200, "✅ Всё в порядке\n\nдиск 45 %", False)

    def test_message_without_request_goes_to_the_owner(self) -> None:
        [part] = RELAY.outgoing({"to": "owner", "task": "watch", "status": "done", "title": "Диск занят на 91 %"})

        assert part.chat == 1

    def test_question_with_yes_gets_buttons_under_the_last_part(self) -> None:
        parts = RELAY.outgoing({"chat": 200, "status": "clarify", "title": "Перезапустить shop_backend?", "text": "x\n" * 3000, "confirm": "перезапустить"})

        assert len(parts) > 1 and parts[-1].ask and not any(part.ask for part in parts[:-1])

    def test_nowhere_to_send_is_dropped(self) -> None:
        assert RELAY.outgoing({"status": "done", "title": "?"}) == []


class TestSplit:
    def test_long_text_splits_by_lines_within_the_limit(self) -> None:
        parts = split("строка\n" * 1000, limit=100)

        assert all(len(part) <= 100 for part in parts) and "".join(parts).count("строка") == 1000


class TestExchange:
    def test_request_appears_in_inbox_new_whole(self, tmp_path: Path) -> None:
        path = Exchange(tmp_path).post({"id": "1", "user": 1, "chat": 1, "text": "привет"})

        assert path.parent == tmp_path / "inbox" / "new" and json.loads(path.read_text(encoding="utf-8"))["text"] == "привет"
        assert list((tmp_path / "inbox" / "tmp").iterdir()) == []

    def test_replies_in_order_and_removed_when_done(self, tmp_path: Path) -> None:
        new = tmp_path / "outbox" / "new"
        new.mkdir(parents=True)
        for name in ("2.json", "1.json"):
            (new / name).write_text('{"to": "owner", "title": "t"}', encoding="utf-8")
        exchange = Exchange(tmp_path)

        assert [path.name for path in exchange.replies()] == ["1.json", "2.json"]
        exchange.done(exchange.replies()[0])
        assert [path.name for path in exchange.replies()] == ["2.json"]
