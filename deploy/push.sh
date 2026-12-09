#!/bin/bash
# Выкатка на VPS с машины разработки: deploy/push.sh  (сервер — алиас SSH в SERVER или в deploy/push.local)
#
#   1. ключ входа контейнера на хост — deploy/build/host_key (создаётся один раз, в git не идёт);
#   0. только закоммиченный код обоих проектов; версия (коммиты) — в образах и в /srv/jericho/VERSION;
#   2. обёртка jericho-host, помощники под root и строка sudoers — из таблицы видов (`jericho_server host-script --out`);
#   3. образы jericho-server и jericho-bot — сборка здесь, перенос docker save | ssh … docker load; старше двух последних —
#      удаляются здесь и на сервере. Бот — из BOT_DIR
#      (по умолчанию бот-образец bot/; любой транспорт по docs/inbox.md каркаса с Dockerfile в корне);
#   4. файлы для install.sh — в ~/jericho-deploy на сервере; секреты — с правами 600.
#
# После: на сервере `sudo bash ~/jericho-deploy/install.sh` (первый раз и после правки видов), затем
# `cd /srv/jericho && docker-compose down && docker-compose up -d`. Новая версия кода без правки видов — только этот скрипт и
# `docker-compose down && docker-compose up -d` на сервере.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
# Свои значения машины разработки — в deploy/push.local (SERVER=…, BOT_DIR=…): его нет в публичном снимке.
# shellcheck source=/dev/null
[ -f "$root/deploy/push.local" ] && . "$root/deploy/push.local"
server="${SERVER:?SERVER — алиас SSH сервера: SERVER=myvps bash deploy/push.sh или строка в deploy/push.local}"
bot="${BOT_DIR:-$root/bot}"
build="$root/deploy/build"
umask 077
mkdir -p "$build"

echo "== Версия: только закоммиченный код"
for repo in "$root" "$bot"; do
    [ -z "$(git -C "$repo" status --porcelain)" ] || { echo "в $repo есть незакоммиченное — сначала коммит"; exit 1; }
done
version="jericho-server $(git -C "$root" rev-parse --short HEAD), bot $(basename "$bot") $(git -C "$bot" rev-parse --short HEAD), $(date -Iseconds)"
echo "$version" > "$build/VERSION"
echo "$version"

echo "== Ключ контейнера и файлы для хоста"
[ -f "$build/host_key" ] || ssh-keygen -q -t ed25519 -N "" -C "jericho-server container" -f "$build/host_key"
rm -rf "$build/host"
# Виды и их образцы — по настройкам сервера (deploy/local.toml), а не этой машины: список сайтов есть только там
# (23.10.2026 помощник site-info не попал в выкатку — его собрали по настройкам ноутбука).
JERICHO_CONFIG_DIR="$root/deploy" "$root/.venv/bin/jericho_server" host-script --out "$build/host"
grep -E '^[A-Z_]+_API_KEY=.' "$root/.env" > "$build/assistant.env" || { echo "нет ключа модели (…_API_KEY=) в $root/.env"; exit 1; }
grep -E '^(BOT_TOKEN|ALLOWED_USER_IDS|OWNER_ID|MAX_TEXT|PER_MINUTE|ANSWER_TIMEOUT)=' "$bot/.env" > "$build/bot.env"
echo "EXCHANGE_DIR=/exchange" >> "$build/bot.env"

echo "== Образы"
# Без -q: в тихом режиме compose 5.5 уходит в bake и спрашивает разрешения на сеть хоста интерактивно.
# GITHUB_TOKEN — если каркас ставится из приватного репозитория; для публичного не нужен.
(cd "$root" && GITHUB_TOKEN="$(gh auth token 2>/dev/null || true)" docker compose build cron 2>&1 | tail -1)
docker build -q --network host -t jericho-bot:latest "$bot" | tail -1
docker tag jericho-server:latest "jericho-server:$(git -C "$root" rev-parse --short HEAD)"     # какой код — видно по образу
docker tag jericho-bot:latest "jericho-bot:$(git -C "$bot" rev-parse --short HEAD)"
docker save jericho-server:latest "jericho-server:$(git -C "$root" rev-parse --short HEAD)" \
    jericho-bot:latest "jericho-bot:$(git -C "$bot" rev-parse --short HEAD)" | gzip -1 | ssh "$server" 'gunzip | docker load'
# Каждая выкатка оставляла образ по 340 МБ (02.11.2026 на сервере их было 25): здесь и там — два последних по коммиту,
# предыдущий — для отката. Занятый контейнером образ docker не удалит.
old_images='for repo in jericho-server jericho-bot; do docker images "$repo" --format "{{.Tag}}" | grep -v "^latest$" | tail -n +3 | sed "s|^|$repo:|" | xargs -r docker rmi >/dev/null 2>&1; done; true'
bash -c "$old_images"
ssh "$server" "$old_images"

echo "== Файлы в ~/jericho-deploy"
ssh "$server" 'umask 077 && rm -rf ~/jericho-deploy && mkdir -p ~/jericho-deploy'
scp -q -r "$root/deploy/install.sh" "$root/deploy/compose.yaml" "$root/deploy/local.toml" "$build/VERSION" \
    "$build/host/jericho-host" "$build/host/jericho-host.sudoers" "$build/host/helpers" "$build/host_key" "$build/host_key.pub" \
    "$build/assistant.env" "$build/bot.env" "$server:jericho-deploy/"
ssh "$server" 'docker-compose -f ~/jericho-deploy/compose.yaml config -q && echo "compose.yaml: docker-compose 1.29 его понимает"'
rm -f "$build/assistant.env" "$build/bot.env"       # ключи API здесь не хранятся: источник — .env проектов

printf '\nГотово. На сервере:\n  sudo bash ~/jericho-deploy/install.sh\n  cd /srv/jericho && docker-compose down && docker-compose up -d\n'
printf 'Перед запуском на сервере останови бота здесь: один токен — один опрос Telegram.\n'
printf 'Менялся deploy/compose.yaml — сначала: cp ~/jericho-deploy/compose.yaml /srv/jericho/ (install.sh копирует его сам).\n'
