"""Что не уходит модели из журналов: адреса посетителей, почта, телефоны, карты, IBAN, ключи и значения в адресах.

Модель — бесплатный уровень Gemini: запросы к нему могут использоваться для обучения. Для разбора «почему падает
контейнер» достаточно ошибки и пути; кто именно заходил на сайт или платил, модели знать незачем.

Имена так не замаскировать — их нельзя узнать образцом. Поэтому записи журналов «как есть» владелец получает
напрямую в чат, а модели — только замаскированное (`tools/log_records.py`, аудит 27.10.2026).
"""

from __future__ import annotations

import re
from collections.abc import Callable


def _card(match: re.Match[str]) -> str:
    """Номер карты — 13–19 цифр, сходится по Луну; номер заказа или время такой проверки почти никогда не проходят."""
    digits = [int(d) for d in re.sub(r"\D", "", match[0])]
    total = sum(d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2) for i, d in enumerate(reversed(digits)))
    return "<card>" if 13 <= len(digits) <= 19 and total % 10 == 0 else match[0]


_RULES: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = (
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<email>"),
    (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b"), "<iban>"),               # UA21 3223 1300 …, DE89 3704 …
    (re.compile(r"(?<![\w.])\d(?:[ -]?\d){12,18}(?![\w.])"), _card),
    # Телефоны: международные «+380 67 123 45 67», «+49 (151) 234-567» и местные «0671234567»; дата и время
    # («2026-10-26 09:28») не начинаются с «+» и с нуля — их образец не трогает.
    (re.compile(r"\+\d[\d ().-]{7,18}\d"), "<phone>"),
    (re.compile(r"(?<![\w.])0\d{9,10}(?![\w.])"), "<phone>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ip>"),
    # IPv6: группы шестнадцатеричных цифр через «:»; хотя бы одна буква a-f — иначе это время «23:14:39»
    (re.compile(r"(?<![\w:])(?=[0-9A-Fa-f:]*[A-Fa-f])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{1,4}(?![\w:])"), "<ip>"),
    (re.compile(r"([?&][\w.-]+=)[^&\s\"']+"), r"\1<…>"),           # значения параметров: в них бывают токены
    (re.compile(r"\b[A-Za-z0-9_-]{32,}\b"), "<token>"),               # ключи, сессии, длинные хеши
)


def redacted(text: str) -> str:
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text


# В коде проекта: значения настроек с секретами — «SECRET_KEY = '…'», «password: …», «MONO_TOKEN=…».
_SECRET = re.compile(r"(?i)\b([\w.]*(?:secret|password|passwd|token|api_key|apikey|private_key|access_key)[\w.]*[\"']?\s*[:=]\s*)(\S.*)$", re.MULTILINE)


def secrets_masked(text: str) -> str:
    """Код и документы проекта уходят модели: значения секретов и всё, что маскирует `redacted`, — нет."""
    return redacted(_SECRET.sub(r"\1<secret>", text))
