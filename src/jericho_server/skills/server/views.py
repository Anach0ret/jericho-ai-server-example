"""Что ассистент может узнать о хосте и что сделать — виды. Это данные: единственное место, где это решено.

Ассистент отправляет по SSH не команду, а **имя вида** с проверенными аргументами. Какая команда за ним стоит,
решает обёртка на хосте (`jericho-host`), а её текст собирается из этой же таблицы (`jericho_server host-script`).
Так две линии защиты — ручка в контейнере и обёртка на хосте — разрешают ровно одно и то же, и список не
переписывается руками в двух местах.

Действий два — перезапуск контейнера и выкатка сайта, и только над тем, что названо в настройках навыка
(`restartable`, `deployable`): эти же списки становятся образцами аргументов в обёртке и помощниках на хосте.
Действие идёт в фоне (`systemd-run`, повтор того же — отказ), итог хост сам кладёт в ящик бота владельцу.

Видам, которым нужен root (`privileged`), на хосте отводится свой помощник `/usr/local/lib/jericho-host/<вид>`:
он принадлежит root, сам ещё раз проверяет аргументы, и в sudoers названы только помощники — без шаблонов
в аргументах. Группы `docker` у пользователя `jericho` нет: она равна root.
"""

from __future__ import annotations

import shlex
from collections.abc import Sequence

from jericho_server.skills.server.entities import STANDARD_LAYOUT, Argument, HostLayout, View

DOCKER = "/usr/bin/docker"      # команды docker — только через помощников под root
BACKGROUND = "/usr/local/lib/jericho-host/background"     # фоновая работа: по окончании — итог в ящик бота
CONTAINERS = "{{.Names}}|{{.State}}|{{.Status}}"

# Виды, которые зовут ручки по имени, — константами: имя здесь и в ручке не разойдётся.
SITE_INFO_VIEW = "site-info"
RESTART_VIEW = "container-restart"
DEPLOY_VIEW = "site-deploy"
STATS = "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}"
APP_LOGS_VIEW = "app-logs"
SITE_PROTECTION_VIEW = "site-protection"
GARBAGE_VIEW = "garbage"
LOAD_HISTORY_VIEW = "load-history"
ACCESS_LOGS_VIEW = "access-logs"
HEALTH = "{{.Name}}|{{.RestartCount}}|{{.State.OOMKilled}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}}|{{.State.StartedAt}}"
PROJECT_DOCS_VIEW = "project-docs"
PROJECT_FILE_VIEW = "project-file"
PROJECTS = "@PROJECTS@"     # в текстах видов — корень проектов хоста (`HostLayout.projects`), подставляет `views()`
PROJECT = r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}"        # папка проекта: без «/» и без точки в начале — из корня не выйти
# Путь внутри проекта: каждая часть — не с точки (ни «..», ни .env и .git), только текст исходников и документов.
SOURCE = r"([A-Za-z0-9_][A-Za-z0-9_.-]*/){0,8}[A-Za-z0-9_][A-Za-z0-9_.-]*\.(py|md|txt|html|toml|cfg|ini|yaml|yml|json|js|ts|vue|css)"

# Журналы приложений — без списков в настройках: всякий проект в корне проектов с папкой по стандарту
# (`backend/data/logs`, проекты Django + Vue) попадает сам. Пояс записей — `TIME_ZONE` проекта (нет — UTC): момент SINCE (epoch) переводится
# в его время, и отбор идёт строками «[ГГГГ-ММ-ДД ЧЧ:ММ:СС». FILE — один журнал (`payment.log`, с его ротацией) или
# all; наружу — записи уровня LEVEL и выше, последние 3000 на файл, с трассировкой: её первая строка, кадры из кода
# проекта (не site-packages) со строкой кода — до 12 строк — и последняя, где само исключение; пропуски — «| …». Ещё —
# счётчики «# файл уровень число» и время последней записи каждого уровня за всю историю файла
# «@ файл уровень время» (на «когда была последняя оплата / ошибка»). Сводка просит WARNING: текст INFO ей не нужен.
# Старые файлы ротации (не менялись с SINCE) не читаются. Root не нужен: журналы читаемы всем.
APP_LOGS = r"""for dir in @PROJECTS@/*/backend/data/logs; do
  [ -d "$dir" ] || continue
  project=${dir#@PROJECTS@/}; project=${project%%/*}
  [ "$PROJECT" = all ] || [ "$PROJECT" = "$project" ] || continue
  zone=$(grep -rhoE "TIME_ZONE *= *['\"][A-Za-z0-9_/+-]+" "@PROJECTS@/$project/backend/config" 2>/dev/null | head -n 1 | grep -oE "[A-Za-z0-9_/+-]+$")
  zone=${zone:-UTC}
  since=$(TZ="$zone" date -d "@$SINCE" "+%Y-%m-%d %H:%M:%S")
  echo "== $project $zone"
  for file in "$dir"/*.log "$dir"/*.log.[0-9]*; do
    [ -f "$file" ] || continue
    name=$(basename "$file")
    [ "$FILE" = all ] || [ "${name%.log*}.log" = "$FILE" ] || continue
    case "$file" in *.log) ;; *) [ -n "$(find "$file" -newermt "@$SINCE" 2>/dev/null)" ] || continue ;; esac
    LC_ALL=C awk -v since="$since" -v name="$name" -v level="$LEVEL" '
      BEGIN { split("DEBUG INFO WARNING ERROR CRITICAL", names, " "); for (i in names) rank[names[i]] = i; least = rank[level] }
      function keep() {
        if (!show) return
        if (lines > taken) { if (lines > taken + 1 || gap) record = record "\n| …"; record = record "\n| " last }
        kept[n++ % 3000] = record; show = 0
      }
      /^\[[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] / {
        keep(); lines = 0; taken = 0; gap = 0; own = 0; count_kept = 0; latest[$3] = substr($0, 2, 19)
        if (latest[$3] < since) next
        count[$3]++
        if (rank[$3] >= least) { show = 1; record = "> " name " " $0 }
        next
      }
      show {
        lines++; last = $0; mine = $0 ~ /File "/ && $0 !~ /site-packages|\/lib\/python[0-9.]*\//
        if ((lines == 1 || own || mine) && count_kept < 12) {
          if (gap) record = record "\n| …"
          record = record "\n| " $0; taken = lines; count_kept++; gap = 0
        } else gap = 1
        own = mine
      }
      END {
        keep()
        for (i = (n > 3000 ? n - 3000 : 0); i < n; i++) print kept[i % 3000]
        for (lvl in count) print "# " name " " lvl " " count[lvl]
        for (lvl in latest) print "@ " name " " lvl " " latest[lvl]
      }
    ' "$file"
  done
done"""

# fail2ban — все клетки, а не одна sshd: «что защищено» видно только целиком (журнал 02.11.2026: ответ «только SSH»
# дала проверка одной клетки). Адреса из «Banned IP list» ручка маскирует.
FAIL2BAN = r"""/usr/bin/fail2ban-client status | sed -n 's/.*Jail list:[[:space:]]*//p' | tr -d ' ' | tr ',' '\n' | while read -r jail; do
  [ -n "$jail" ] && /usr/bin/fail2ban-client status "$jail"
done"""

# Конфиг nginx сайта по server_name — так же, как в карточке сайта.
SITE_CONF = r"""conf=$(grep -l -E "^[[:space:]]*server_name[^;]*[[:space:]](www[.])?${SITE//./[.]}([[:space:];]|$)" /etc/nginx/sites-enabled/* 2>/dev/null)"""

# Защита сайта — что настроено, а не что можно настроить (журнал 02.11.2026: «ограничения в nginx не настроены» при
# limit_req на двух сайтах — проверки не было): строки конфига про лимиты, User-Agent, 444, доступ, заголовки, их
# include; общие зоны из nginx.conf; заголовки настоящего ответа сайта и его robots.txt.
SITE_PROTECTION = SITE_CONF + r"""
echo "nginx.conf и conf.d — общее:"
grep -n -H -E "limit_req_zone|limit_conn_zone|server_tokens|http_user_agent" /etc/nginx/nginx.conf /etc/nginx/conf.d/*.conf 2>/dev/null | sed 's|^/etc/nginx/||; s/^/  /'
[ -n "$conf" ] || echo "сайта нет в sites-enabled"
for f in $conf; do
  echo "$(basename "$f") — строки про защиту:"
  grep -n -E "limit_req|limit_conn|http_user_agent|return[[:space:]]+444|deny|allow|add_header|server_tokens|client_max_body_size|include|if[[:space:]]*[(]" "$f" | sed -E 's/^([0-9]+):[[:space:]]*/  \1: /'
  for inc in $(grep -h -o -E "^[[:space:]]*include[[:space:]]+[^;]+" "$f" | awk '{print $2}'); do
    case "$inc" in /*) ;; *) inc="/etc/nginx/$inc" ;; esac        # относительный include — от /etc/nginx
    for g in $inc; do
      [ -f "$g" ] && grep -n -E "limit_req|http_user_agent|return[[:space:]]+444|deny|add_header" "$g" | sed "s|^|  $g:|"
    done
  done
done
echo "заголовки ответа https://$SITE/:"
curl -sS -o /dev/null -D - --max-time 10 "https://$SITE/" 2>&1 | tr -d '\r' | grep -i -E "^(HTTP/|server:|strict-transport-security:|content-security-policy:|x-frame-options:|x-content-type-options:|referrer-policy:|permissions-policy:|curl:)" | sed 's/^/  /'
echo "robots.txt:"
robots=$(curl -sS --max-time 10 -w '\n%{http_code}' "https://$SITE/robots.txt" 2>&1)
echo "  код ответа $(printf '%s\n' "$robots" | tail -n 1)"
printf '%s\n' "$robots" | sed '$d' | head -n 25 | sed 's/^/  /'"""

# Журналы доступа сайта с момента SINCE (epoch) — сводка, без строк: запросы, коды, самые частые пути и пути с 404,
# агенты, сети /24 (последний октет скрыт: для блокировки сети его хватает, человека по нему не узнать), запросы по
# часам. Пути — без строки запроса (в ней бывают токены); свой проверяющий агент (jericho-server) — отдельным числом.
# Файлы — текущий, .1 и сжатые, если менялись после SINCE. Под root: у старых файлов ротации нет ACL.
ACCESS_LOGS = SITE_CONF + r"""
logs=$(grep -h -o -E "^[[:space:]]*access_log[[:space:]]+/[^; ]+" $conf 2>/dev/null | awk '{print $2}' | sort -u)
[ -n "$logs" ] || logs=/var/log/nginx/access.log
echo "files $logs"
for log in $logs; do
  for f in "$log" "$log".1 "$log".[0-9]*.gz; do
    [ -f "$f" ] || continue
    [ -n "$(find "$f" -newermt "@$SINCE" 2>/dev/null)" ] || continue
    case "$f" in *.gz) zcat -- "$f" ;; *) cat -- "$f" ;; esac
  done
done | gawk -v since="$SINCE" '
  BEGIN { split("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec", m, " "); for (i in m) month[m[i]] = i }
  function top(counts, label,    keys, n, i) {
    n = asorti(counts, keys, "@val_num_desc")
    for (i = 1; i <= n && i <= 12; i++) print label, counts[keys[i]], keys[i]
  }
  {
    if (!match($0, /^([^ ]+) [^ ]+ [^ ]+ \[([0-9]+)\/([A-Za-z]+)\/([0-9]+):([0-9]+):([0-9]+):([0-9]+) [^]]*\] "([^"]*)" ([0-9]{3}) [^ ]+ "[^"]*" "([^"]*)"/, a)) next
    t = mktime(a[4] " " month[a[3]] " " a[2] " " a[5] " " a[6] " " a[7])
    if (t < since) next
    agent = a[10]
    if (agent == "jericho-server") { own++; next }
    total++; status[substr(a[9], 1, 1) "xx"]++
    split(a[8], request, " "); path = request[2]; sub(/[?#].*/, "", path); path = substr(path, 1, 80)
    paths[path]++
    if (a[9] == "404") { missing[path]++; missed++ }
    split(a[1], octet, ".")
    nets[length(octet) == 4 ? octet[1] "." octet[2] "." octet[3] ".*" : "ipv6"]++
    if (tolower(agent) ~ /bot|crawl|spider|scan|python|curl|wget|go-http|okhttp|zgrab|masscan|nikto|headless/ || agent == "-" || agent == "") bots++
    agents[substr(agent, 1, 140)]++
    hours[strftime("%d.%m %H:00", t)]++
  }
  END {
    print "requests", total + 0; print "monitor", own + 0; print "bots", bots + 0; print "missing", missed + 0
    for (s in status) print "status", s, status[s]
    top(paths, "path"); top(missing, "404"); top(agents, "agent"); top(nets, "net")
    n = asorti(hours, order); for (i = 1; i <= n; i++) print "hour", order[i], hours[order[i]]
  }'"""

# Обновления: сколько ждёт, нужна ли перезагрузка, каким службам — перезапуск (needrestart, только список: `-r l`),
# что сделал unattended-upgrades. Под root: без него needrestart не видит чужие процессы.
UPDATES = r"""upgradable=$(apt list --upgradable 2>/dev/null | grep upgradable)
echo "upgradable $(printf '%s' "$upgradable" | grep -c .)"
echo "security $(printf '%s' "$upgradable" | grep -c -- -security)"
[ -f /var/run/reboot-required ] && echo "reboot-required $(tr '\n' ' ' < /var/run/reboot-required.pkgs 2>/dev/null)"
echo "== needrestart"
needrestart -b -r l 2>/dev/null | grep -E '^NEEDRESTART-(KCUR|KEXP|KSTA|SVC|CONT)'
echo "== unattended-upgrades"
grep -h -E 'Packages that (will be|were) upgraded|All upgrades installed|No packages found|ERROR|WARNING' \
  /var/log/unattended-upgrades/unattended-upgrades.log 2>/dev/null | tail -n 8"""

# История нагрузки по часам за день (sysstat пишет каждые 10 минут): средняя и пиковая нагрузка, процессор, ожидание
# диска, steal (отнято соседями по VPS), память. Свёрнуто кодом — модель не складывает 144 строки сама.
LOAD_HISTORY = r"""file=/var/log/sysstat/sa$(date -d "$DAYS days ago" +%d)
[ -f "$file" ] || { echo "no history for $DAYS days ago" >&2; exit 3; }
echo "day $(date -d "$DAYS days ago" +%d.%m.%Y), cores $(nproc)"
LC_ALL=C sadf -d -T "$file" -- -q -u -r | gawk -F';' '
  /^#/ { delete col; for (i = 1; i <= NF; i++) col[$i] = i; next }
  { h = substr($3, 12, 2); seen[h] = 1 }
  "ldavg-1" in col { v = $col["ldavg-1"]; load[h] += v; nl[h]++; if (v > peak[h]) peak[h] = v }
  "%idle" in col { cpu[h] += 100 - $col["%idle"]; io[h] += $col["%iowait"]; steal[h] += $col["%steal"]; nc[h]++ }
  "%memused" in col { mem[h] += $col["%memused"]; nm[h]++ }
  END {
    n = asorti(seen, hours)
    for (i = 1; i <= n; i++) {
      h = hours[i]
      printf "hour %s:00 load %.2f peak %.2f cpu %.1f%% iowait %.1f%% steal %.1f%% mem %.1f%%\n", h,
        nl[h] ? load[h] / nl[h] : 0, peak[h], nc[h] ? cpu[h] / nc[h] : 0, nc[h] ? io[h] / nc[h] : 0,
        nc[h] ? steal[h] / nc[h] : 0, nm[h] ? mem[h] / nm[h] : 0
    }
  }'"""

# Отчёт lynis: сам аудит идёт ночью по таймеру пакета (`lynis.timer`, ~00:00), здесь — только чтение готового.
# Первым — состояние службы SSH: 07.11.2026 ассистент вывел «sshd не перезапускался» из uptime хоста (задача 102).
# Оно до отчёта, чтобы его не срезала обрезка вывода с конца и не пропустил ранний выход без отчёта (ревью 11.11).
SECURITY_AUDIT = r"""echo "== ssh: с каких пор работает служба (время работы сервера о перезапуске sshd не говорит)"
systemctl show ssh.service ssh.socket -p Id -p ActiveState -p ActiveEnterTimestamp 2>/dev/null
report=/var/log/lynis-report.dat
[ -f "$report" ] || { echo "no report: lynis has not run yet (lynis.timer, nightly)"; exit 0; }
grep -E '^(report_datetime_end|lynis_version|hardening_index)=' "$report"
echo "== warnings"
grep '^warning\[\]=' "$report" | cut -d= -f2-
echo "== suggestions"
grep '^suggestion\[\]=' "$report" | cut -d= -f2- | head -n 50"""

# Мусор на сервере — что можно убрать, только чтение: ассистент советует, удаляет владелец (02.11.2026 руками нашлись
# 22 старых образа, тома и образы остановленного Plausible, конфиг nginx на мёртвый порт — освободилось 4 ГБ).
# Разделы «== …»; у тома — проект compose (чей), дата, размер: в томе бывают данные, а не мусор.
GARBAGE = r"""echo "== docker: образы без тега"
docker images -f dangling=true --format '{{.ID}}|{{.Size}}|{{.CreatedSince}}' | while IFS='|' read -r id size since; do
  [ -n "$(docker ps -a -q --filter "ancestor=$id")" ] || echo "$id $size $since"     # без тега ≠ без контейнера
done
echo "== docker: образы без контейнеров"
docker images --format '{{.Repository}}:{{.Tag}}|{{.ID}}|{{.Size}}|{{.CreatedSince}}' | grep -v '^<none>' | while IFS='|' read -r ref id size since; do
  [ -n "$(docker ps -a -q --filter "ancestor=$id")" ] || echo "$ref | $size | $since"
done
echo "== docker: тома без контейнеров"
for v in $(docker volume ls -q -f dangling=true); do
  project=$(docker volume inspect -f '{{if .Labels}}{{index .Labels "com.docker.compose.project"}}{{end}}' "$v")
  printf '%s | проект %s | создан %s | %s\n' "$v" "${project:--}" "$(docker volume inspect -f '{{.CreatedAt}}' "$v" | cut -c1-10)" \
    "$(du -sh "$(docker volume inspect -f '{{.Mountpoint}}' "$v")" 2>/dev/null | cut -f1)"
done
echo "== docker: остановленные контейнеры"
docker ps -a -f status=exited -f status=created --format '{{.Names}} | {{.Image}} | {{.Status}}'
echo "== docker: занято и можно освободить"
docker system df --format '{{.Type}}: {{.Size}}, можно освободить {{.Reclaimable}}'
echo "== nginx: включённые сайты, за которыми никто не слушает"
for f in /etc/nginx/sites-enabled/*; do
  for port in $(grep -o -E 'proxy_pass[[:space:]]+http://(127[.]0[.]0[.]1|localhost):[0-9]+' "$f" | grep -o -E '[0-9]+$' | sort -u); do
    [ -n "$(ss -tlnH "sport = :$port")" ] || echo "$(basename "$f") → порт $port: никто не слушает (посетители получают 502)"
  done
done
echo "== nginx: конфиги в sites-available, которые не включены"
for f in /etc/nginx/sites-available/*; do
  [ -e "/etc/nginx/sites-enabled/$(basename "$f")" ] || echo "$(basename "$f") | изменён $(stat -c %y "$f" | cut -d' ' -f1)"
done
echo "== сертификаты, для которых нет сайта"
names=$(grep -h -o -E '^[[:space:]]*server_name[^;]+' /etc/nginx/sites-enabled/* | sed 's/server_name//' | tr -s ' \t' '\n' | sort -u)
for d in /etc/letsencrypt/live/*/; do
  [ -f "$d/cert.pem" ] || continue
  name=$(basename "$d")
  printf '%s\n' "$names" | grep -q -x -F -- "$name" || echo "$name | до $(openssl x509 -in "$d/cert.pem" -noout -enddate | cut -d= -f2)"
done
echo "== журналы"
journalctl --disk-usage
find /var/log -type f -size +50M -printf '%s %p\n' 2>/dev/null | sort -rn | head -n 10 | awk '{printf "%d МБ %s\n", $1 / 1048576, $2}'
echo "== пакеты"
echo "autoremove уберёт пакетов: $(apt-get -s autoremove 2>/dev/null | grep -c '^Remv')"
echo "кеш apt: $(du -sh /var/cache/apt 2>/dev/null | cut -f1)"
echo "ядер установлено: $(dpkg -l 'linux-image-[0-9]*' 2>/dev/null | grep -c '^ii'), работает $(uname -r)"
echo "== проекты, к которым не ведёт ни сайт, ни контейнер"
for d in @PROJECTS@/*/; do
  name=$(basename "$d")
  grep -r -q -s -F -- "@PROJECTS@/$name" /etc/nginx/sites-enabled/ && continue
  docker ps -a --format '{{.Names}}' | grep -q -i -F -- "$name" && continue
  echo "$name | $(du -sh --exclude=node_modules "$d" 2>/dev/null | cut -f1) | изменён $(stat -c %y "$d" | cut -d' ' -f1)"
done"""

# Документы проекта — что за сайт и как устроен: *.md до третьего уровня, кроме зависимостей и скрытых папок.
PROJECT_DOCS = r"""cd "@PROJECTS@/$PROJECT" 2>/dev/null || { echo "no project $PROJECT" >&2; exit 3; }
find . -maxdepth 3 -name '*.md' -not -path '*/node_modules/*' -not -path '*/.*' -printf '%P %s\n' | sort"""

# Файл проекта — 41 строка вокруг LINE (место из трассировки) или, при LINE=0, первые 150 (документ). Путь трассировки
# в контейнере — `/app/…` = папка `backend/`: ищется и так, и от корня проекта. Ссылка наружу из проекта — отказ.
PROJECT_FILE = r"""root=$(realpath "@PROJECTS@/$PROJECT" 2>/dev/null) || { echo "no project $PROJECT" >&2; exit 3; }
for candidate in "$root/backend/$SOURCE" "$root/$SOURCE"; do
  [ -f "$candidate" ] || continue
  real=$(realpath "$candidate")
  case "$real" in "$root"/*) ;; *) echo "outside the project" >&2; exit 2 ;; esac
  if [ "$LINE" -eq 0 ]; then from=1; to=150; else from=$(( LINE > 20 ? LINE - 20 : 1 )); to=$(( LINE + 20 )); fi
  echo "== ${real#"$root"/} — строк $(wc -l < "$real")"
  awk -v from="$from" -v to="$to" 'NR >= from && NR <= to { printf "%5d  %s\n", NR, $0 }' "$real"
  exit 0
done
echo "no file $SOURCE" >&2; exit 3"""

VIEWS = (
    View("uptime", "uptime -p", "сколько работает сервер"),
    View("load", "cat /proc/loadavg; nproc", "средняя нагрузка за 1, 5 и 15 минут и число ядер"),
    View("memory", "free -m", "память и подкачка, МБ"),
    View(
        "disk", "df -h --output=target,size,used,avail,pcent -x tmpfs -x devtmpfs -x overlay -x squashfs -x efivarfs",
        "место на дисках",
    ),
    View(
        "processes", "ps -eo pid,user,pcpu,pmem,etime,comm --sort=-pcpu --no-headers | head -n 15",
        "15 процессов с наибольшей нагрузкой: pid, пользователь, % CPU, % памяти, сколько работает, имя",
    ),
    View(
        "containers", f"{DOCKER} ps -a --format '{CONTAINERS}'",
        "контейнеры: имя | состояние | статус (с какого времени, перезапуски, healthy)",
        privileged=True,
    ),
    View(
        "container-stats", f"{DOCKER} stats --no-stream --format '{STATS}'",
        "нагрузка контейнеров: имя | % CPU | память",
        privileged=True,
    ),
    View(
        "container-logs", f'{DOCKER} logs --tail "$LINES" -- "$CONTAINER" 2>&1 | tail -n 200',
        "последние строки журнала контейнера",
        arguments=(Argument("CONTAINER", r"[A-Za-z0-9_.-]{1,64}"), Argument("LINES", r"[0-9]{1,3}")),
        privileged=True,
    ),
    View("failed-services", "systemctl --failed --no-pager --plain --no-legend", "упавшие службы systemd"),
    View(
        "updates", UPDATES,
        "обновления: сколько ждёт и из них security; нужна ли перезагрузка; каким службам нужен перезапуск; что сделал "
        "unattended-upgrades",
        privileged=True,
    ),
    View("traffic-volume", "vnstat -d 7; vnstat -m 3", "трафик сервера: по дням за неделю и по месяцам (vnstat)"),
    View(
        "security-audit", SECURITY_AUDIT,
        "аудит безопасности lynis (ночной): индекс защищённости, предупреждения, советы", privileged=True,
    ),
    View(
        "nginx-errors",
        'today=$(date +%Y/%m/%d); for f in /var/log/nginx/*error.log; do printf "%s %s\\n" "$(basename "$f")" "$(grep -c "^$today" "$f")"; done',
        "сколько ошибок в журналах nginx за сегодня, по файлам — только числа, без адресов посетителей",
    ),
    View(
        "fail2ban", FAIL2BAN, "fail2ban: какие клетки включены и по каждой — сколько отбито и сколько адресов забанено",
        privileged=True,
    ),
    View(
        "listening-ports", "ss -tlnpH | awk '{print $4, $6}'",
        "какие порты слушают и какой процесс: адрес:порт процесс — 0.0.0.0 и [::] открыты наружу, 127.0.0.1 — только изнутри",
        privileged=True,
    ),
    View(
        "container-health", f"{DOCKER} inspect --format '{HEALTH}' $({DOCKER} ps -aq)",
        "здоровье контейнеров: имя | перезапусков | убит нехваткой памяти | healthcheck | запущен с",
        privileged=True,
    ),
    View(
        "oom", "journalctl -k --since -7d --no-pager -o short-iso | grep -i -E 'out of memory|oom-kill|killed process' | tail -n 30",
        "за 7 дней: когда ядро убивало процессы из-за нехватки памяти",
        privileged=True,
    ),
    View(
        "service-errors", "journalctl -p err --since -24h --no-pager -o short-iso | tail -n 60",
        "ошибки служб из системного журнала за сутки, последние 60",
        privileged=True,
    ),
    View("timers", "systemctl list-timers --all --no-pager", "все таймеры systemd: что, когда в следующий раз и когда было"),
    View("nginx-test", "nginx -t 2>&1", "проверка конфигурации nginx: синтаксис и файлы", privileged=True),
    View("docker-disk", f"{DOCKER} system df", "сколько места занимают образы, контейнеры, тома и кеш сборки", privileged=True),
    View("certbot-timer", "systemctl list-timers --all --no-pager certbot.timer", "когда certbot в следующий раз продлит сертификаты"),
)


# Карточка сайта — всё, что о нём видно на хосте, только чтение: конфиг nginx (имена, с каких пор включён, откуда
# статика, куда прокси), сертификат (первый выпуск, до какого числа текущий, сколько продлений, домены), контейнеры
# (по порту из proxy_pass и по имени), проект (папка в корне проектов: ветка, последний коммит, размер, выкатывается ли).
# Под root: archive и docker закрыты для остальных, git — с safe.directory (репозитории не root).
SITE_INFO = f"""base="${{SITE%%.*}}"
conf=$(grep -l -E "^[[:space:]]*server_name[^;]*[[:space:]](www[.])?${{SITE//./[.]}}([[:space:];]|$)" /etc/nginx/sites-enabled/* 2>/dev/null)
echo "nginx:"
for f in $conf; do
  printf '  %s — включён %s, изменён %s\\n' "$(basename "$f")" "$(stat -c %y "$f" | cut -d. -f1)" "$(stat -L -c %y "$f" | cut -d. -f1)"
  printf '  имена: %s\\n' "$(grep -h -o -E '^[[:space:]]*server_name[[:space:]]+[^;]+' "$f" | sed 's/server_name//' | tr -s ' ' '\\n' | grep . | sort -u | tr '\\n' ' ')"
  grep -h -o -E '^[[:space:]]*root[[:space:]]+[^;]+' "$f" | awk '{{print "  статика: " $2}}' | sort -u
  grep -h -o -E 'proxy_pass[[:space:]]+[^;]+' "$f" | awk '{{print "  прокси: " $2}}' | sort -u
done
echo "сертификат:"
for d in /etc/letsencrypt/archive/"$SITE" /etc/letsencrypt/archive/"$SITE"-[0-9]*; do
  [ -d "$d" ] || continue
  first=$(ls "$d"/cert*.pem | sort -V | head -n 1); last=$(ls "$d"/cert*.pem | sort -V | tail -n 1)
  printf '  %s — первый выпущен %s, выпусков %s\\n' "$(basename "$d")" "$(openssl x509 -in "$first" -noout -startdate | cut -d= -f2)" "$(ls "$d"/cert*.pem | wc -l)"
  printf '  текущий до %s; домены: %s\\n' "$(openssl x509 -in "$last" -noout -enddate | cut -d= -f2)" "$(openssl x509 -in "$last" -noout -ext subjectAltName | grep -o -E 'DNS:[^,]+' | sed 's/DNS://' | tr '\\n' ' ')"
done
echo "контейнеры:"
ports=$(grep -h -o -E 'proxy_pass[[:space:]]+http://(localhost|127[.]0[.]0[.]1):[0-9]+' $conf 2>/dev/null | grep -o -E '[0-9]+$' | sort -u)
for p in $ports; do
  {DOCKER} ps -a --filter "publish=$p" --format "{{{{.Names}}}} (порт $p) — {{{{.Image}}}}, создан {{{{.CreatedAt}}}}, {{{{.Status}}}}" | sed 's/^/  /'
done
if [ -z "$ports" ]; then          # прокси на порт нет (статика) — контейнеры по имени сайта
  {DOCKER} ps -a --format '{{{{.Names}}}} — {{{{.Image}}}}, создан {{{{.CreatedAt}}}}, {{{{.Status}}}}' | grep -i -F -- "$base" | sed 's/^/  /' || true
fi
echo "проект:"
deployable="@DEPLOYABLE@"
for dir in $(grep -h -o -E '@PROJECTS@/[^/; ]+' $conf 2>/dev/null | sort -u); do
  [ -d "$dir" ] || continue
  name=$(basename "$dir")
  printf '  %s — %s\\n' "$dir" "$(du -sh --exclude=node_modules --exclude=.git "$dir" 2>/dev/null | cut -f1)"
  git -c safe.directory='*' -C "$dir" log -1 --format='  ветка '"$(git -c safe.directory='*' -C "$dir" rev-parse --abbrev-ref HEAD 2>/dev/null)"', последний коммит %h %ci — %s' 2>/dev/null || echo "  не git"
  case " $deployable " in *" $name "*) echo "  выкатка: есть (deploy_site)" ;; *) echo "  выкатки нет" ;; esac
done"""


def views(
    restartable: Sequence[str] = (), deployable: Sequence[str] = (), sites: Sequence[str] = (), layout: HostLayout = STANDARD_LAYOUT,
) -> tuple[View, ...]:
    """Чтение — всегда; действие — только если в настройках названо, над чем его можно делать. Пути и команда выкатки —
    из `layout` (файл машины): в тексты видов они попадают уже проверенными образцами настроек."""
    def placed(text: str) -> str:
        return text.replace(PROJECTS, layout.projects).replace("@DEPLOYABLE@", " ".join(deployable))

    reads: list[View] = [
        View(
            APP_LOGS_VIEW, placed(APP_LOGS),
            "журналы приложений Django: записи уровня LEVEL и выше с трассировкой, счётчики и последние записи — с момента SINCE",
            arguments=(
                Argument("PROJECT", f"(all|{PROJECT})"), Argument("SINCE", r"[0-9]{9,11}"),
                Argument("FILE", f"(all|{PROJECT})"), Argument("LEVEL", "(DEBUG|INFO|WARNING|ERROR|CRITICAL)"),
            ),
        ),
        View(
            GARBAGE_VIEW, placed(GARBAGE),
            "мусор на сервере: образы и тома без контейнеров, остановленные контейнеры, сайты на мёртвый порт, выключенные "
            "конфиги, сертификаты без сайта, журналы, пакеты, проекты без сайта — только чтение",
            privileged=True,
        ),
        View(
            LOAD_HISTORY_VIEW, LOAD_HISTORY, "нагрузка, процессор, память по часам за день (sysstat)",
            arguments=(Argument("DAYS", r"[0-9]|[12][0-9]"),),
        ),
        View(PROJECT_DOCS_VIEW, placed(PROJECT_DOCS), "документы проекта (*.md) с размером", arguments=(Argument("PROJECT", PROJECT),)),
        View(
            PROJECT_FILE_VIEW, placed(PROJECT_FILE), "строки файла проекта вокруг LINE (0 — начало файла)",
            arguments=(Argument("PROJECT", PROJECT), Argument("SOURCE", SOURCE), Argument("LINE", r"[0-9]{1,6}")),
        ),
    ]
    if sites:
        reads.append(View(
            SITE_PROTECTION_VIEW, SITE_PROTECTION,
            "защита сайта: строки nginx про лимиты, User-Agent, 444, доступ, заголовки; заголовки ответа; robots.txt",
            arguments=(Argument("SITE", _one_of(sites)),),
        ))
        reads.append(View(
            ACCESS_LOGS_VIEW, ACCESS_LOGS,
            "журналы доступа сайта с момента SINCE: запросы, коды, частые пути и 404, агенты, сети /24, по часам",
            arguments=(Argument("SITE", _one_of(sites)), Argument("SINCE", r"[0-9]{9,11}")),
            privileged=True,
        ))
        reads.append(View(
            SITE_INFO_VIEW, placed(SITE_INFO),
            "карточка сайта: nginx (имена, с каких пор, статика, прокси), сертификат (первый, текущий, продления, домены), "
            "контейнеры, проект (ветка, последний коммит, размер, выкатка)",
            arguments=(Argument("SITE", _one_of(sites)),),
            privileged=True,
        ))
    actions: list[View] = []
    if restartable:
        actions.append(View(
            RESTART_VIEW,
            f'systemd-run --unit="jericho-restart-$CONTAINER" --collect --quiet {BACKGROUND} "Перезапуск $CONTAINER" {DOCKER} restart -- "$CONTAINER"',
            "перезапустить контейнер — в фоне; итог придёт отдельным сообщением",
            arguments=(Argument("CONTAINER", _one_of(restartable)),),
            privileged=True,
            changes=True,
        ))
    if deployable and layout.deploy:
        actions.append(View(
            DEPLOY_VIEW,
            f'systemd-run --unit="jericho-deploy-$SITE" --collect --quiet {BACKGROUND} "Выкатка $SITE" {shlex.join(layout.deploy)} "$SITE"',
            "выкатить сайт командой выкатки хоста — в фоне; итог придёт отдельным сообщением",
            arguments=(Argument("SITE", _one_of(deployable)),),
            privileged=True,
            changes=True,
        ))
    return (*VIEWS, *reads, *actions)


def _one_of(names: Sequence[str]) -> str:
    """Образец «одно из названных» — для обёртки и помощника на хосте. Имена — `[A-Za-z0-9_.-]` (проверяют настройки);
    экранируется только точка: «\\-» в регулярных выражениях bash ведёт себя по-разному."""
    return "(" + "|".join(name.replace(".", r"\.") for name in names) + ")"
