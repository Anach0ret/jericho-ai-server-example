"""Настройки ассистента jericho-server: что включено и с какими значениями.

Уровни, от слабого к сильному: умолчания каркаса → этот файл → файлы машины (`/config/local.toml` в контейнере).
Вариант выбирает переменная `JERICHO_CONFIGURATION`; без неё — `Live`.

Пути `/exchange` и `~/…` — контейнерные: HOME=/data (журнал, отчёты, состояние), `/exchange` — папка обмена
с ботом. Кто может писать боту (`inbox.users`), сайты (`server.sites`) и вход на хост (`server.host`) — в файле машины.
"""

from __future__ import annotations

from pathlib import Path

from jericho.backends.openai_api.settings import OpenAiSettings
from jericho.core import AgentSettings, OutputSettings, Settings
from jericho.modules.inbox.settings import InboxSettings
from jericho.modules.tasks.settings import DeferredSettings, ScheduledCommand, ScheduledTask, TasksSettings

from jericho_server.skills.server.settings import ServerSettings

EXCHANGE = Path("/exchange")
TO_OWNER = OutputSettings(kind="mailbox", mailbox=EXCHANGE / "outbox")      # сводки, итоги, напоминания — владельцу в чат


class Base(Settings):
    INSTALLED_SERVICES: tuple[str, ...] = ()
    # Поручения приходят сообщениями бота (inbox), уточнение — следующим сообщением (dialogue), по расписанию —
    # задачи и отложенные поручения (tasks), «что было» — по своему журналу (journal_reader). Модуля files нет:
    # 13 его ручек — треть промпта каждого хода модели, а на сервере ассистенту нечего делать с файлами.
    INSTALLED_MODULES: tuple[str, ...] = (
        "jericho.modules.dialogue", "jericho.modules.inbox", "jericho.modules.tasks", "jericho.modules.journal_reader",
    )
    TASK_MIDDLEWARE: tuple[str, ...] = ("jericho.modules.dialogue",)
    INSTALLED_SKILLS: tuple[str, ...] = ("jericho_server.skills.server",)
    PRELOADED_SKILLS: tuple[str, ...] = ("server",)     # навык один: руководство сразу в промпте, без хода load_skill
    PROMPT_SECTIONS: tuple[str, ...] = (
        "jericho_server.settings:prompt/role.md",
        "jericho.core.prompting:sections/skills.md",
        "jericho.core.prompting:sections/confirmations.md",
        "jericho.modules.dialogue:prompt.md",
        "jericho.modules.inbox:prompt.md",
        "jericho.modules.tasks:prompt.md",
        "jericho.modules.journal_reader:prompt.md",
        "jericho.core.prompting:sections/edge_cases.md",
        "jericho.core.prompting:sections/format_report.md",
    )
    state_name: str = "jericho-server"
    # Вопрос «да?» в Telegram: человек отвечает не сразу — вопрос ждёт 2 часа (у голоса за столом — 2 минуты).
    confirmation_minutes: int = 120
    timezone: str = "Europe/Berlin"
    # Модель — Gemini бесплатно, по протоколу OpenAI. Ключ из AI Studio — в GEMINI_API_KEY (.env, не в git).
    # Бесплатный уровень может учиться на запросах: ручки отдают модели сводки, а не сырые журналы с адресами.
    agent: AgentSettings = AgentSettings(backend="jericho.backends.openai_api", reply_form="report")
    openai_api: OpenAiSettings = OpenAiSettings(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        # Основная — Flash, а не Flash Lite: замер 27.10.2026 — днём бесплатные Lite стоят в очереди 15–30 с на ход
        # (ответ «да» одним токеном — 30 с), Flash — 5–8 с и точнее выполняет правила. Дневной лимит у Flash ниже, но
        # сервер делает 5–30 запросов в сутки; кончится — ход берёт следующая модель списка.
        model="gemini-3.6-flash",
        fallback_models=("gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"),
        api_key_env="GEMINI_API_KEY",
    )
    tasks: TasksSettings = TasksSettings(
        scheduler="cron",           # в контейнере systemd нет: расписание исполняет supercronic
        items={
            "morning": ScheduledTask(
                text="утренняя сводка по серверу: нагрузка, память, диск, контейнеры, упавшие службы, сайты и сертификаты, ошибки в журналах приложений за сутки; первым — что требует внимания",
                schedule="0 8 * * *",
                output=TO_OWNER,
            ),
            # Мусор копится незаметно (02.11.2026 нашлось 4 ГБ): раз в неделю — что можно убрать, с командами.
            # Что доказанно лишнее, решает код (`application/garbage.py`); остальное — вопросом владельцу (задача 102).
            "garbage": ScheduledTask(
                text="еженедельная проверка мусора на сервере: что можно убрать и сколько места освободится — команды только для находок removable; у check_purpose спроси, нужно ли, без команды удаления",
                schedule="0 9 * * 1",
                output=TO_OWNER,
            ),
            # lynis проходит ночью по своему таймеру; по понедельникам — что изменилось и что усилить.
            "security": ScheduledTask(
                text="еженедельный аудит безопасности сервера по отчёту lynis и обновлениям: предупреждения, 3–5 главных советов, нужны ли обновления и перезагрузка; советы про SSH, файрвол и вход — с риском потерять доступ и способом вернуть его",
                schedule="15 9 * * 1",
                output=TO_OWNER,
            ),
        },
        # Тревоги — кодом, без модели: дёшево, предсказуемо и работает, даже если модель недоступна.
        commands={"watch": ScheduledCommand(command=("watch",), schedule="*/10 * * * *")},
        deferred=DeferredSettings(enabled=True, output=TO_OWNER),
    )
    # Затянулся вопрос «да?» — одно напоминание с кнопками через 30 минут; истёк — «вопрос истёк, ничего не сделано».
    inbox: InboxSettings = InboxSettings(directory=EXCHANGE, poll_seconds=0.5, remind_minutes=30)
    # Сайты, контейнеры для перезапуска, сайты для выкатки, корень проектов, команда выкатки, вход на хост — всё про
    # конкретный сервер — в файле машины (`deploy/local.example.toml`). Действия — только над названным там и после
    # «да». Контейнеры самого ассистента (jericho_*) туда не вписывать: перезапуск оборвал бы его собственный ответ.
    server: ServerSettings = ServerSettings(alerts=TO_OWNER)


class Live(Base):
    """Обычная работа."""


class DryRun(Base):
    """Вхолостую: ручки вызываются, но меняющие команды только записываются в журнал. Своя папка состояния."""

    dry_run: bool = True
    state_name: str = "jericho-server-dry"


class Eval(DryRun):
    """Прогон проверочных фраз (`jericho_server eval`): вхолостую и со своими папками состояния."""

    state_name: str = "jericho-server-eval"
