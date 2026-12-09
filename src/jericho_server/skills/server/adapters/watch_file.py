"""Что проверка `watch` помнит между запусками — в файле JSON в папке состояния ассистента."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from jericho_server.skills.server.application.watch import WatchState


class WatchFile:
    """Испорченный или пропавший файл — пустая память: худшее, что будет, — тревога придёт ещё раз."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> WatchState:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return WatchState(
                streaks={str(key): int(value) for key, value in data["streaks"].items()},
                sent={str(key): datetime.fromisoformat(value) for key, value in data["sent"].items()},
                errors={str(key): datetime.fromisoformat(value) for key, value in data.get("errors", {}).items()},
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return WatchState({}, {})

    def save(self, state: WatchState) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "streaks": dict(state.streaks),
            "sent": {key: time.isoformat() for key, time in state.sent.items()},
            "errors": {key: time.isoformat() for key, time in state.errors.items()},
        }
        descriptor, temporary = tempfile.mkstemp(dir=self._path.parent, prefix=f"{self._path.name}.", suffix=".tmp")
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
        os.replace(temporary, self._path)
