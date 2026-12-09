#!/bin/bash
# Подготовка VPS к ассистенту jericho-server. Запускает владелец: sudo bash ~/jericho-deploy/install.sh
# Файлы рядом кладёт deploy/push.sh с машины разработки. Повторный запуск безопасен: каждый шаг идемпотентен.
#
# Что делает:
#   1. пользователь jericho — без групп и пароля, вход только по ключу контейнера ассистента;
#   2. /usr/local/bin/jericho-host — обёртка: по SSH пропускает только виды из таблицы навыка server;
#      /usr/local/lib/jericho-host/<вид> — помощники под root для видов docker, сами проверяют аргументы;
#   3. /etc/sudoers.d/jericho-host — только эти помощники (группа docker = root, её у jericho нет);
#   4. право читать журналы ошибок nginx (ACL, и для новых файлов после logrotate);
#   5. /srv/jericho — compose.yaml, config/ (local.toml, ключ, known_hosts), data/, exchange/, ключи API;
#   6. sshd: PermitRootLogin prohibit-password (root — только по ключу; пароли и так выключены).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
owner="${SUDO_USER:?запусти через sudo от своего пользователя: sudo bash install.sh}"
target=/srv/jericho
uid=1000                                   # пользователь в контейнерах ассистента и бота

[ "$(id -u)" -eq 0 ] || { echo "Запусти через sudo: sudo bash $0"; exit 1; }
for file in jericho-host jericho-host.sudoers host_key host_key.pub compose.yaml local.toml assistant.env bot.env VERSION; do
    [ -f "$here/$file" ] || { echo "Нет $here/$file — сначала deploy/push.sh на машине разработки"; exit 1; }
done
step() { printf '\n== %s\n' "$*"; }

step "1. Пользователь jericho"
if id jericho >/dev/null 2>&1; then echo "уже есть"; else useradd --create-home --shell /bin/bash jericho && echo "создан"; fi
passwd -l jericho >/dev/null
echo "группы: $(id -nG jericho)"

step "2. Обёртка /usr/local/bin/jericho-host и помощники под root"
bash -n "$here/jericho-host"
install -o root -g root -m 755 "$here/jericho-host" /usr/local/bin/jericho-host
install -d -o root -g root -m 755 /usr/local/lib/jericho-host
rm -f /usr/local/lib/jericho-host/*          # помощники видов, которых больше нет, не остаются
for helper in "$here"/helpers/*; do
    bash -n "$helper"
    install -o root -g root -m 755 "$helper" /usr/local/lib/jericho-host/
done
echo "поставлены: $(ls /usr/local/lib/jericho-host | tr '\n' ' ')"

step "3. sudoers"
visudo -cf "$here/jericho-host.sudoers"
install -o root -g root -m 440 "$here/jericho-host.sudoers" /etc/sudoers.d/jericho-host
echo "поставлен"

step "4. Вход по ключу: только обёртка и только из сетей Docker"
install -d -o jericho -g jericho -m 700 /home/jericho/.ssh
printf 'restrict,command="/usr/local/bin/jericho-host",from="172.16.0.0/12" %s\n' "$(cat "$here/host_key.pub")" > /home/jericho/.ssh/authorized_keys
chown jericho:jericho /home/jericho/.ssh/authorized_keys
chmod 600 /home/jericho/.ssh/authorized_keys
echo "ключ: $(cut -d' ' -f3 "$here/host_key.pub")"

step "5. Журналы ошибок nginx — на чтение"
setfacl -m u:jericho:rx /var/log/nginx
setfacl -d -m u:jericho:r /var/log/nginx          # и для файлов, которые logrotate создаст потом
for log in /var/log/nginx/*error.log; do setfacl -m u:jericho:r "$log"; done
echo "готово"

step "6. Папка $target"
install -d -o "$owner" -g "$owner" -m 750 "$target"
install -d -o "$uid" -g "$uid" -m 700 "$target/data" "$target/exchange" "$target/config"
install -o "$owner" -g "$owner" -m 640 "$here/compose.yaml" "$target/compose.yaml"
install -o "$uid" -g "$uid" -m 600 "$here/local.toml" "$target/config/local.toml"
install -o "$uid" -g "$uid" -m 600 "$here/host_key" "$target/config/host_key"
printf 'host.docker.internal %s\n' "$(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)" > "$target/config/known_hosts"
chown "$uid:$uid" "$target/config/known_hosts"
chmod 600 "$target/config/known_hosts"          # ассистент читает его от того же пользователя; остальным — незачем (E015)
install -o "$owner" -g "$owner" -m 600 "$here/assistant.env" "$target/assistant.env"
install -o "$owner" -g "$owner" -m 600 "$here/bot.env" "$target/bot.env"
shred -u "$here/host_key" "$here/assistant.env" "$here/bot.env"     # секреты — только в $target
echo "готово; секреты из $here удалены"

step "7. sshd: root только по ключу"
cat > /etc/ssh/sshd_config.d/50-root-by-key.conf <<'SSHD'
# jericho-server/deploy/install.sh: вход root — только по ключу.
PermitRootLogin prohibit-password
SSHD
sshd -t
systemctl reload ssh
echo "PermitRootLogin: $(sshd -T | awk '/^permitrootlogin/ {print $2}')"

step "8. Проверка обёртки"
for view in load disk containers nginx-errors; do
    if SSH_ORIGINAL_COMMAND="$view" sudo -u jericho /usr/local/bin/jericho-host >/dev/null 2>&1; then echo "  $view — да"; else echo "  $view — НЕТ"; fi
done
if SSH_ORIGINAL_COMMAND="id" sudo -u jericho /usr/local/bin/jericho-host >/dev/null 2>&1; then echo "  id — ПРОПУЩЕН (ошибка!)"; else echo "  id — отказ, как и должно"; fi

install -o "$owner" -g "$owner" -m 644 "$here/VERSION" "$target/VERSION"
printf '\nГотово (%s). Запуск — от %s, без sudo:\n  cd %s && docker-compose down && docker-compose up -d && docker-compose logs -f\n' "$(cat "$here/VERSION")" "$owner" "$target"
