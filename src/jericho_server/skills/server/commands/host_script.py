"""Команда `host-script` — файлы для хоста из таблицы видов: обёртка, помощники под root, строка sudoers."""

from __future__ import annotations

import argparse
from pathlib import Path

from jericho_server.skills.server.application.host_script import helpers, sudoers, wrapper
from jericho_server.skills.server.entities import HostLayout, View


class HostScriptCommand:
    name = "host-script"
    help = "файлы для хоста по таблице видов: без --out — обёртка jericho-host в stdout; --out ПАПКА — все файлы"

    def __init__(self, views: tuple[View, ...], layout: HostLayout) -> None:
        self._views = views          # таблица с действиями из настроек этой машины: они же — образцы на хосте
        self._layout = layout

    def configure(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--out", type=Path, help="папка: jericho-host, jericho-host.sudoers, helpers/<вид>")

    def run(self, args: argparse.Namespace) -> None:
        if args.out is None:
            print(wrapper(self._views), end="")
            return
        (args.out / "helpers").mkdir(parents=True, exist_ok=True)
        (args.out / "jericho-host").write_text(wrapper(self._views), encoding="utf-8")
        (args.out / "jericho-host.sudoers").write_text(sudoers(self._views), encoding="utf-8")
        for name, text in helpers(self._views, self._layout).items():
            (args.out / "helpers" / name).write_text(text, encoding="utf-8")
        print(f"Файлы для хоста — в {args.out}")
