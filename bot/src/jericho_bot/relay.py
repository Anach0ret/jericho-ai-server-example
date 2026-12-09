"""Что бот делает с сообщениями — без Telegram: кто может писать, как выглядит запрос, куда и как уходит ответ."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

TELEGRAM_LIMIT = 4096      # столько знаков Telegram принимает в одном сообщении
STATUS_MARK = {"done": "✅", "clarify": "❓", "refused": "🚫", "failed": "⚠️", "stopped": "⏹", "ignored": "…"}


@dataclass(frozen=True, slots=True)
class Outgoing:
    chat: int
    text: str
    ask: bool = False          # под этой частью — кнопки «Да» и «Нет»


@dataclass(frozen=True, slots=True)
class Relay:
    owner: int                       # кому сообщения без запроса (`"to": "owner"`)
    allowed: frozenset[int]          # кто может писать; ассистент сверяет ещё раз по своему списку
    max_text: int = 2000             # длиннее — не передаём: ассистенту хватит, а модели дешевле

    def request(self, user: int, chat: int, text: str) -> dict[str, object] | None:
        """Запрос в папку обмена; чужой или слишком длинный — None (бот молчит или просит короче)."""
        if user not in self.allowed or not text.strip() or len(text) > self.max_text:
            return None
        return {"id": uuid.uuid4().hex, "user": user, "chat": chat, "text": text.strip()}

    def outgoing(self, message: Mapping[str, object]) -> list[Outgoing]:
        """Ответ — в чат запроса; без запроса и с `to: owner` — владельцу. Длинное — частями, кнопки — под последней."""
        chat = self._chat(message)
        if chat is None:
            return []
        title, body = str(message.get("title", "")), str(message.get("text", ""))
        mark = STATUS_MARK.get(str(message.get("status", "")), "")
        text = f"{mark} {title}".strip() + (f"\n\n{body}" if body else "")
        parts = [Outgoing(chat, part) for part in split(text)]
        if message.get("confirm") and parts:
            parts[-1] = Outgoing(chat, parts[-1].text, ask=True)
        return parts

    def _chat(self, message: Mapping[str, object]) -> int | None:
        if message.get("to") == "owner":
            return self.owner
        chat = str(message.get("chat", ""))
        return int(chat) if chat.lstrip("-").isdigit() else None


def split(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Части не длиннее `limit`, по строкам, где можно."""
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > 0 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return [*parts, text] if text else parts
