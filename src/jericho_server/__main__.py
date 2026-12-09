"""Точка входа ассистента: называет каркасу свой проект и передаёт ему управление.

Команда `jericho_server` — то же, что `manage.py` у проекта на Django: `jericho_server ask "…"`, `jericho_server check`.
"""

import os


def main() -> None:
    os.environ.setdefault("JERICHO_SETTINGS_MODULE", "jericho_server.settings")
    from jericho import main as run

    run()


if __name__ == "__main__":
    main()
