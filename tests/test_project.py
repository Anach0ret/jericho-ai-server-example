import argparse
import logging
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from jericho.bootstrap import build_commands
from jericho.core.assembly.installation import Installation


@pytest.fixture
def installation(tmp_path: Path) -> Iterator[Installation]:
    """Настоящий проект, но состояние и файлы машины — во временной папке."""
    logger = logging.getLogger("jericho")
    handlers, level, propagate = list(logger.handlers), logger.level, logger.propagate
    environment = {
        Installation.SETTINGS_VARIABLE: "jericho_server.settings",
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_RUNTIME_DIR": str(tmp_path / "run"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
    }
    yield Installation.discover(environment, tmp_path, sys.executable)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    for handler in handlers:
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = propagate


class TestProject:
    def test_assistant_is_assembled_and_passes_the_structure_checks(self, installation: Installation) -> None:
        """То же, что `jericho_server check`: настройки собираются, правила структуры соблюдены."""
        commands = {command.name: command for command in build_commands(installation)}

        commands["check"].run(argparse.Namespace())      # при замечаниях команда завершается с ошибкой

    def test_without_the_model_key_a_phrase_fails_politely(
        self, installation: Installation, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Ключ Gemini читается при первом поручении, а не при сборке: без него ассистент собирается и честно говорит,
        что модель недоступна. Сеть тест не трогает."""
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        commands = {command.name: command for command in build_commands(installation)}

        commands["ask"].run(argparse.Namespace(phrase="что с сервером?"))

        assert capsys.readouterr().out.startswith("[failed]")

    def test_schedule_has_the_morning_report_weekly_checks_the_watch_and_the_tick(
        self, installation: Installation, capsys: pytest.CaptureFixture[str]
    ) -> None:
        commands = {command.name: command for command in build_commands(installation)}

        commands["timers"].run(argparse.Namespace(action="crontab"))

        lines = [line for line in capsys.readouterr().out.splitlines() if not line.startswith("#")]
        assert [line.removesuffix("; fi").split()[-1] for line in lines] == ["morning", "garbage", "security", "watch", "due"]
        assert "JERICHO_UNATTENDED=1" in lines[3]          # проверка порогов — без человека
