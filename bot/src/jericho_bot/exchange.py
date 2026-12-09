"""Папка обмена с ассистентом — Maildir по договору docs/inbox.md каркаса: запросы в `inbox/`, ответы из `outbox/`.

Файл пишется в `tmp/` и переносится в `new/` одним `rename` — читатель половинки не увидит. Каркас для этого боту
не нужен: это просто файлы JSON, поэтому транспорт может быть на чём угодно.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


class Exchange:
    def __init__(self, root: Path) -> None:
        self._inbox = root / "inbox"
        self._outbox = root / "outbox"

    def post(self, request: dict[str, object]) -> Path:
        """Запрос ассистенту. Имя растёт со временем — по нему видно, что пришло раньше."""
        for part in ("tmp", "new"):
            (self._inbox / part).mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=self._inbox / "tmp", suffix=".tmp")
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(request, stream, ensure_ascii=False)
        target = self._inbox / "new" / f"{time.time_ns()}.{os.getpid()}.json"
        os.replace(temporary, target)
        return target

    def replies(self) -> list[Path]:
        """Ответы и сообщения без запроса, по порядку прихода."""
        folder = self._outbox / "new"
        return sorted(folder.glob("*.json")) if folder.is_dir() else []

    @staticmethod
    def read(path: Path) -> dict[str, Any]:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{path.name}: не объект JSON")
        return data

    @staticmethod
    def done(path: Path) -> None:
        """Забрал и отдал — удалил."""
        path.unlink(missing_ok=True)
