"""Бот-образец: Telegram ↔ папка обмена ассистента. Только транспорт — о сервере и модели он ничего не знает.

Настройки — переменные окружения: `BOT_TOKEN`, `OWNER_ID`, `ALLOWED_USER_IDS` (через запятую, владелец — тоже),
`EXCHANGE_DIR` (по умолчанию `/exchange`), `MAX_TEXT`. Запуск: `python -m jericho_bot`.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, ContextTypes, MessageHandler, filters

from jericho_bot.exchange import Exchange
from jericho_bot.relay import Relay

logger = logging.getLogger("jericho_bot")
POLL_SECONDS = 0.5
YES_NO = InlineKeyboardMarkup([[InlineKeyboardButton("Да", callback_data="да"), InlineKeyboardButton("Нет", callback_data="нет")]])


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # httpx пишет каждый запрос с адресом, а в адресе Telegram — токен бота: в журнал (docker logs) он попасть не должен.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    owner = int(os.environ["OWNER_ID"])
    allowed = frozenset(int(item) for item in os.environ.get("ALLOWED_USER_IDS", "").replace(" ", "").split(",") if item) | {owner}
    relay = Relay(owner, allowed, int(os.environ.get("MAX_TEXT", "2000")))
    exchange = Exchange(Path(os.environ.get("EXCHANGE_DIR", "/exchange")))

    async def accept(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        message, user = update.effective_message, update.effective_user
        if message is None or user is None or message.text is None:
            return
        request = relay.request(user.id, message.chat_id, message.text)
        if request is None:
            if user.id in allowed:
                await message.reply_text(f"Слишком длинно — до {relay.max_text} знаков.")
            return
        exchange.post(request)

    async def answer_button(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        """Кнопка «Да»/«Нет» — это просто сообщение «да» или «нет» (docs/inbox.md)."""
        query, user = update.callback_query, update.effective_user
        if query is None or user is None or query.message is None:
            return
        await query.answer()
        await query.edit_message_reply_markup(None)
        request = relay.request(user.id, query.message.chat.id, str(query.data))
        if request is not None:
            exchange.post(request)

    async def deliver(application: Application) -> None:
        while True:
            for path in exchange.replies():
                try:
                    for part in relay.outgoing(exchange.read(path)):
                        await application.bot.send_message(part.chat, part.text, reply_markup=YES_NO if part.ask else None)
                except Exception:
                    logger.exception("не доставлено: %s", path.name)   # испорченное не держит очередь
                exchange.done(path)
            await asyncio.sleep(POLL_SECONDS)

    delivery: list[asyncio.Task[None]] = []

    async def start_delivery(application: Application) -> None:
        delivery.append(asyncio.create_task(deliver(application)))

    async def stop_delivery(_: Application) -> None:
        for task in delivery:
            task.cancel()

    application = (
        Application.builder().token(os.environ["BOT_TOKEN"]).post_init(start_delivery).post_shutdown(stop_delivery).build()
    )
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, accept))
    application.add_handler(CallbackQueryHandler(answer_button))
    application.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
