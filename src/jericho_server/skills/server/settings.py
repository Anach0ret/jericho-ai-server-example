"""Настройки навыка server."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Self

from jericho.core import CommandLine, OutputSettings, SkillSettings
from pydantic import Field, field_validator, model_validator

from jericho_server.skills.server.entities import HostLayout

NAME = r"[A-Za-z0-9_.-]{1,64}"      # имя контейнера или сайта: оно же станет образцом в обёртке на хосте
HOST_PATH = r"/[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*"     # путь на хосте: он попадёт в обёртку — только простые знаки


class ServerSettings(SkillSettings):
    # Как дойти до хоста: начало команды SSH до обёртки jericho-host. Пусто — виды выполняются на этой же машине
    # (проба без сервера; в контейнере тогда виден контейнер, а не хост). Задаёт файл машины.
    host: CommandLine = ()
    sites: tuple[str, ...] = ()                       # имена сайтов для проверки по HTTPS: «example.com»
    # Действия — только над названным здесь, и только после «да» в чате. Пусто — действия нет вовсе.
    restartable: tuple[str, ...] = ()                 # контейнеры, которые можно перезапустить: «shop_backend»
    deployable: tuple[str, ...] = ()                  # сайты, которые выкатывает команда `deploy`: «shop»
    # Как устроен хост — всё это задаёт файл машины (`deploy/local.example.toml`).
    projects: str = Field(default="/srv/projects", pattern=f"^{HOST_PATH}$")    # корень проектов сайтов
    deploy: CommandLine = ()            # команда выкатки, имя сайта — последним: «sudo -u deploy -H /usr/local/bin/deploy-site»
    exchange_on_host: str = Field(default="/srv/jericho/exchange", pattern=f"^{HOST_PATH}$")   # папка обмена на хосте
    exchange_uid: int = Field(default=1000, ge=0)     # uid бота и ассистента в контейнерах: чьи файлы в папке обмена
    max_chars: int = Field(default=4000, ge=200)      # сколько вывода отдать модели за один вызов
    # Telegram ID владельца. Журналы, записи и код сайтов — только ему (аудит 27.10.2026: прав по сайтам пока нет);
    # записи «как есть» уходят ему в чат напрямую. Задаёт файл машины; пусто — только запуску без пользователя.
    owner: str = ""
    site_timeout: float = Field(default=10.0, gt=0, le=60)
    cpu_percent: float = Field(default=80.0, gt=0, le=800)    # процесс выше — тревога со второй проверки подряд
    disk_percent: int = Field(default=85, ge=1, le=100)
    certificate_days: int = Field(default=14, ge=1)
    repeat_minutes: int = Field(default=60, ge=1)             # одна и та же тревога — не чаще
    # Куда тревоги: в ящик бота владельцу. Не указан ящик — ответы выводятся в терминал (stdout).
    alerts: OutputSettings = OutputSettings(kind="mailbox", mailbox=Path("/exchange/outbox"))

    @model_validator(mode="after")
    def _deploy_needs_a_command(self) -> Self:
        if self.deployable and not self.deploy:
            raise ValueError("server.deployable names sites, but server.deploy (the deploy command) is empty")
        return self

    @property
    def layout(self) -> HostLayout:
        return HostLayout(self.projects, tuple(self.deploy), self.exchange_on_host, self.exchange_uid)

    @field_validator("restartable", "deployable")
    @classmethod
    def _names_are_plain(cls, names: tuple[str, ...]) -> tuple[str, ...]:
        wrong = [name for name in names if not re.fullmatch(NAME, name)]
        if wrong:
            raise ValueError(f"names must be latin letters, digits, '_', '.', '-': {', '.join(wrong)}")
        return names
