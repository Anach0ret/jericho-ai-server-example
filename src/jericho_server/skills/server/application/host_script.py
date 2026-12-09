"""Обёртка `jericho-host`, помощники под root и строка sudoers для хоста — из таблицы видов, а не руками.

Обёртка стоит в `authorized_keys` пользователя `jericho` как `command=`: что бы ни пришло по SSH, выполняется она.
Она берёт имя вида из `SSH_ORIGINAL_COMMAND`, проверяет аргументы теми же образцами и выполняет только свою
команду. Виду, которому нужен root, — свой помощник: обёртка зовёт его через `sudo -n`, а он проверяет аргументы
ещё раз. В sudoers — только пути помощников: шаблоны в аргументах sudo не нужны (новый sudo их и не примет).
"""

from __future__ import annotations

from collections.abc import Sequence

from jericho_server.skills.server.entities import STANDARD_LAYOUT, HostLayout, View

HELPERS = "/usr/local/lib/jericho-host"
GENERATED = "Собрано `jericho_server host-script`, не править руками: виды — в skills/server/views.py."

WRAPPER = f"""#!/bin/bash
# jericho-host — что ассистенту можно узнать о хосте. {GENERATED}
# Вход: в ~jericho/.ssh/authorized_keys — restrict,command="/usr/local/bin/jericho-host" <ключ>
set -u
deny() {{ logger -t jericho-host "denied: ${{SSH_ORIGINAL_COMMAND:-}}"; echo "not allowed" >&2; exit 2; }}
read -r -a words <<< "${{SSH_ORIGINAL_COMMAND:-}}"
view="${{words[0]:-}}"
set -- "${{words[@]:1}}"
case "$view" in
"""
WRAPPER_END = """  *) deny ;;
esac
"""


def wrapper(views: Sequence[View]) -> str:
    """Текст обёртки: на каждый вид — проверка числа и вида аргументов и его команда (или его помощник)."""
    return WRAPPER + "".join(_case(view) for view in views) + WRAPPER_END


def helpers(views: Sequence[View], layout: HostLayout = STANDARD_LAYOUT) -> dict[str, str]:
    """Помощники под root: имя файла → текст. Аргументы проверяются здесь ещё раз — помощник зовут через sudo.

    Если среди видов есть действия, к ним добавляется `background` — фоновая работа с итогом в ящик бота
    (папка обмена и uid — из `layout`, файл машины).
    """
    background = {"background": _background(layout)} if any(view.changes for view in views) else {}
    return background | {
        view.name: f"#!/bin/bash\n# {HELPERS}/{view.name} — вид «{view.name}» под root. {GENERATED}\n"
        + "deny() { echo \"not allowed\" >&2; exit 2; }\n"
        + "".join(f"{line}\n" for line in _checks(view))
        + f"{view.command}\n"
        for view in views
        if view.privileged
    }


def _background(layout: HostLayout) -> str:
    return BACKGROUND.replace("@EXCHANGE@", layout.exchange).replace("@UID@", str(layout.uid))


BACKGROUND = f"""#!/bin/bash
# {HELPERS}/background — фоновая работа по поручению ассистента. {GENERATED}
# Запускает её systemd-run из помощника вида (имя службы — защита от повтора); сюда пользователь jericho не ходит.
# По окончании итог — в ящик бота владельцу: «готово» или «сбой» и последние строки вывода.
set -u
title="$1"; shift
mkdir -p /var/log/jericho-host
log="/var/log/jericho-host/$(date +%Y%m%d-%H%M%S)-$$.log"
"$@" > "$log" 2>&1
code=$?
/usr/bin/python3 - "$title" "$code" "$log" <<'PY'
import json, os, sys, tempfile, time
title, code, log = sys.argv[1], int(sys.argv[2]), sys.argv[3]
with open(log, encoding="utf-8", errors="replace") as file:
    tail = file.read().splitlines()[-15:]
done = code == 0
message = {{
    "to": "owner", "task": title, "status": "done" if done else "failed",
    "title": f"{{title}}: готово" if done else f"{{title}}: сбой (код {{code}})", "text": "\\n".join(tail),
}}
box = "@EXCHANGE@/outbox"
for part in ("tmp", "new"):
    os.makedirs(f"{{box}}/{{part}}", exist_ok=True)
descriptor, temporary = tempfile.mkstemp(dir=f"{{box}}/tmp", suffix=".tmp")
with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
    json.dump(message, stream, ensure_ascii=False)
os.chown(temporary, @UID@, @UID@)                # бот и ассистент в контейнерах — их uid
os.replace(temporary, f"{{box}}/new/{{time.time_ns()}}.{{os.getpid()}}.host.json")
PY
"""


def sudoers(views: Sequence[View], user: str = "jericho") -> str:
    """Файл для `/etc/sudoers.d/`: только помощники видов, которым нужен root. Проверять — `visudo -cf`."""
    commands = ", ".join(f"{HELPERS}/{view.name}" for view in views if view.privileged)
    return f"# {GENERATED}\n{user} ALL=(root) NOPASSWD: {commands}\n"


def _case(view: View) -> str:
    arguments = " ".join(f'"${index}"' for index in range(1, len(view.arguments) + 1))
    run = f"sudo -n {HELPERS}/{view.name} {arguments}".rstrip() if view.privileged else view.command
    return f"  {view.name})\n" + "".join(f"    {line}\n" for line in (*_checks(view), run)) + "    ;;\n"


def _checks(view: View) -> list[str]:
    """Число аргументов, образец каждого и присваивание его переменной, которую ждёт команда."""
    checks = [f"[ $# -eq {len(view.arguments)} ] || deny"]
    checks += [f'[[ "${index}" =~ ^{argument.pattern}$ ]] || deny' for index, argument in enumerate(view.arguments, start=1)]
    return checks + [f'{argument.name}="${index}"' for index, argument in enumerate(view.arguments, start=1)]
